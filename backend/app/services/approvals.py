"""Approval chain by amount.

Rules say: invoices with total >= min_amount need a sign-off at `level` from a user whose role
is at least `approver_role`. Levels are signed in order. A user's personal approval_limit (if set)
caps what they can sign. With no rules, one approval from any reviewer is enough.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import Approval, ApprovalRule, Invoice
from ..security import Principal


def rules_for(db: Session, total: float | None) -> list[ApprovalRule]:
    rules = db.scalars(select(ApprovalRule).where(ApprovalRule.is_active.is_(True)).order_by(ApprovalRule.level)).all()
    amount = abs(total or 0)
    return [r for r in rules if amount >= r.min_amount]


def required_levels(db: Session, inv: Invoice) -> list[ApprovalRule]:
    rules = rules_for(db, inv.total)
    # one rule per level (highest role wins if several apply at the same level)
    by_level: dict[int, ApprovalRule] = {}
    for r in rules:
        by_level[r.level] = r
    return [by_level[k] for k in sorted(by_level)]


def approved_levels(inv: Invoice) -> set[int]:
    return {a.level for a in inv.approvals if a.action == "approved"}


def next_level(db: Session, inv: Invoice) -> ApprovalRule | None:
    done = approved_levels(inv)
    return next((r for r in required_levels(db, inv) if r.level not in done), None)


def can_sign(p: Principal, rule: ApprovalRule | None, inv: Invoice) -> tuple[bool, str]:
    if p.is_machine:
        return False, "API keys cannot approve invoices"
    if rule is None:
        if not p.has_role("reviewer"):
            return False, "Viewers cannot approve"
    elif not p.has_role(rule.approver_role):
        return False, f"Level {rule.level} ({rule.name}) needs role '{rule.approver_role}'"
    if p.approval_limit is not None and inv.total is not None and abs(inv.total) > p.approval_limit:
        return False, f"Your approval limit is {p.approval_limit:,.2f}"
    if rule is not None and any(a.user_email == p.email and a.action == "approved" for a in inv.approvals):
        return False, "The same person cannot sign two approval levels"
    return True, ""


def sign(db: Session, inv: Invoice, p: Principal, comment: str | None) -> bool:
    """Record one approval. Returns True when the chain is complete."""
    rule = next_level(db, inv)
    level = rule.level if rule else 1
    db.add(Approval(invoice_id=inv.id, user_email=p.email, level=level, action="approved", comment=comment))
    db.flush()
    db.refresh(inv)
    return next_level(db, inv) is None
