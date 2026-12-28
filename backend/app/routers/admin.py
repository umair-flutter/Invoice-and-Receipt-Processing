"""Auth, users, approval rules, runtime settings, vendors and purchase orders."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import (ApprovalRule, Invoice, PurchaseOrder, RUNTIME_KEYS, User, Vendor, all_runtime, audit,
                  get_db, set_runtime)
from ..schemas import (ApprovalRuleIn, ChangePasswordRequest, ApprovalRuleOut, LoginRequest, PurchaseOrderIn, PurchaseOrderOut,
                       UserCreate, UserOut, VendorOut, VendorUpdate)
from ..security import Principal, create_token, get_principal, hash_password, require, verify_password
from ..validation import normalize_vendor

router = APIRouter()


# --- auth ---------------------------------------------------------------------
@router.post("/auth/login", tags=["auth"])
def login(body: LoginRequest, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(func.lower(User.email) == body.email.lower().strip()))
    if not user or not user.is_active or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Wrong email or password")
    return {"token": create_token(user), "user": UserOut.model_validate(user)}


@router.get("/auth/me", tags=["auth"])
def me(p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    user = db.get(User, p.id)
    if user is None:
        return {"id": p.id, "email": p.email, "role": p.role, "name": "API key"}
    return UserOut.model_validate(user)


@router.post("/auth/change-password", tags=["auth"])
def change_password(body: ChangePasswordRequest, p: Principal = Depends(get_principal),
                    db: Session = Depends(get_db)):
    user = db.get(User, p.id)
    if user is None:
        raise HTTPException(403, "API keys have no password")
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "Current password is wrong")
    user.password_hash = hash_password(body.new_password)
    audit(db, "password_changed", None, p.email)
    db.commit()
    return {"ok": True}


# --- users ----------------------------------------------------------------------
@router.get("/users", response_model=list[UserOut], tags=["users"])
def list_users(db: Session = Depends(get_db), _: Principal = Depends(require("admin"))):
    return db.scalars(select(User).order_by(User.created_at)).all()


@router.post("/users", response_model=UserOut, tags=["users"])
def create_user(body: UserCreate, db: Session = Depends(get_db), p: Principal = Depends(require("admin"))):
    if db.scalar(select(User).where(func.lower(User.email) == body.email.lower())):
        raise HTTPException(409, "A user with that email exists")
    if len(body.password) < 8:
        raise HTTPException(422, "Password must be at least 8 characters")
    user = User(email=body.email.lower(), name=body.name, role=body.role, approval_limit=body.approval_limit,
                password_hash=hash_password(body.password))
    db.add(user)
    audit(db, "user_created", None, p.email, email=user.email, role=user.role)
    db.commit()
    return user


@router.patch("/users/{user_id}", response_model=UserOut, tags=["users"])
def update_user(user_id: str, body: dict, db: Session = Depends(get_db), p: Principal = Depends(require("admin"))):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(404, "User not found")
    for k in ("name", "role", "approval_limit", "is_active"):
        if k in body:
            setattr(user, k, body[k])
    if body.get("password"):
        user.password_hash = hash_password(body["password"])
    audit(db, "user_updated", None, p.email, user=user.email)
    db.commit()
    return user


# --- approval rules ---------------------------------------------------------------
@router.get("/approval-rules", response_model=list[ApprovalRuleOut], tags=["settings"])
def list_rules(db: Session = Depends(get_db), _: Principal = Depends(get_principal)):
    return db.scalars(select(ApprovalRule).order_by(ApprovalRule.level, ApprovalRule.min_amount)).all()


@router.post("/approval-rules", response_model=ApprovalRuleOut, tags=["settings"])
def create_rule(body: ApprovalRuleIn, db: Session = Depends(get_db), p: Principal = Depends(require("admin"))):
    rule = ApprovalRule(**body.model_dump())
    db.add(rule)
    audit(db, "rule_created", None, p.email, **body.model_dump())
    db.commit()
    return rule


@router.put("/approval-rules/{rule_id}", response_model=ApprovalRuleOut, tags=["settings"])
def update_rule(rule_id: str, body: ApprovalRuleIn, db: Session = Depends(get_db),
                p: Principal = Depends(require("admin"))):
    rule = db.get(ApprovalRule, rule_id)
    if not rule:
        raise HTTPException(404, "Rule not found")
    for k, v in body.model_dump().items():
        setattr(rule, k, v)
    audit(db, "rule_updated", None, p.email, **body.model_dump())
    db.commit()
    return rule


@router.delete("/approval-rules/{rule_id}", tags=["settings"])
def delete_rule(rule_id: str, db: Session = Depends(get_db), p: Principal = Depends(require("admin"))):
    rule = db.get(ApprovalRule, rule_id)
    if rule:
        db.delete(rule)
        audit(db, "rule_deleted", None, p.email, name=rule.name)
        db.commit()
    return {"ok": True}


# --- runtime settings ----------------------------------------------------------------
@router.get("/settings", tags=["settings"])
def get_app_settings(db: Session = Depends(get_db), _: Principal = Depends(get_principal)):
    return all_runtime(db)


@router.put("/settings", tags=["settings"])
def put_app_settings(body: dict, db: Session = Depends(get_db), p: Principal = Depends(require("admin"))):
    unknown = set(body) - RUNTIME_KEYS
    if unknown:
        raise HTTPException(422, f"Unknown settings: {', '.join(sorted(unknown))}")
    for k, v in body.items():
        set_runtime(db, k, v)
    audit(db, "settings_updated", None, p.email, **body)
    db.commit()
    return all_runtime(db)


# --- vendors -------------------------------------------------------------------------
@router.get("/vendors", response_model=list[VendorOut], tags=["vendors"])
def list_vendors(q: str | None = None, db: Session = Depends(get_db), _: Principal = Depends(get_principal)):
    stmt = select(Vendor).order_by(Vendor.name)
    if q:
        stmt = stmt.where(Vendor.name.ilike(f"%{q}%"))
    return db.scalars(stmt).all()


@router.get("/vendors/{vendor_id}", tags=["vendors"])
def get_vendor(vendor_id: str, db: Session = Depends(get_db), _: Principal = Depends(get_principal)):
    v = db.get(Vendor, vendor_id)
    if not v:
        raise HTTPException(404, "Vendor not found")
    recent = db.scalars(select(Invoice).where(Invoice.vendor_id == vendor_id)
                        .order_by(Invoice.invoice_date.desc()).limit(20)).all()
    totals = db.execute(select(Invoice.currency, func.sum(Invoice.total), func.count())
                        .where(Invoice.vendor_id == vendor_id).group_by(Invoice.currency)).all()
    return {**VendorOut.model_validate(v).model_dump(), "extraction_hints": v.extraction_hints,
            "spend": [{"currency": c, "total": round(t or 0, 2), "count": n} for c, t, n in totals],
            "recent": [{"id": i.id, "invoice_number": i.invoice_number, "invoice_date": i.invoice_date,
                        "total": i.total, "currency": i.currency, "status": i.status} for i in recent]}


@router.patch("/vendors/{vendor_id}", response_model=VendorOut, tags=["vendors"])
def update_vendor(vendor_id: str, body: VendorUpdate, db: Session = Depends(get_db),
                  p: Principal = Depends(require("reviewer"))):
    v = db.get(Vendor, vendor_id)
    if not v:
        raise HTTPException(404, "Vendor not found")
    data = body.model_dump(exclude_unset=True)
    for k, val in data.items():
        setattr(v, k, val)
    if "name" in data and data["name"]:
        v.normalized_name = normalize_vendor(data["name"])
    audit(db, "vendor_updated", None, p.email, vendor=v.name, **{k: str(x) for k, x in data.items()})
    db.commit()
    return v


@router.post("/vendors/{vendor_id}/merge/{other_id}", response_model=VendorOut, tags=["vendors"])
def merge_vendor(vendor_id: str, other_id: str, db: Session = Depends(get_db),
                 p: Principal = Depends(require("approver"))):
    """Merge `other` into `vendor` (e.g. 'ACME Inc' and 'Acme Incorporated')."""
    keep, drop = db.get(Vendor, vendor_id), db.get(Vendor, other_id)
    if not keep or not drop or keep.id == drop.id:
        raise HTTPException(404, "Vendor not found")
    for inv in db.scalars(select(Invoice).where(Invoice.vendor_id == drop.id)).all():
        inv.vendor_id = keep.id
    for po in db.scalars(select(PurchaseOrder).where(PurchaseOrder.vendor_id == drop.id)).all():
        po.vendor_id = keep.id
    keep.aliases = list(dict.fromkeys([*(keep.aliases or []), drop.name, *(drop.aliases or [])]))
    stats = dict(keep.category_stats or {})
    for cat, info in (drop.category_stats or {}).items():
        cur = dict(stats.get(cat, {"name": info.get("name"), "count": 0}))
        cur["count"] = cur.get("count", 0) + info.get("count", 0)
        stats[cat] = cur
    keep.category_stats = stats
    keep.invoice_count = (keep.invoice_count or 0) + (drop.invoice_count or 0)
    db.delete(drop)
    audit(db, "vendor_merged", None, p.email, kept=keep.name, merged=drop.name)
    db.commit()
    return keep


# --- purchase orders --------------------------------------------------------------------
@router.get("/purchase-orders", response_model=list[PurchaseOrderOut], tags=["purchase orders"])
def list_pos(status: str | None = None, db: Session = Depends(get_db), _: Principal = Depends(get_principal)):
    stmt = select(PurchaseOrder).order_by(PurchaseOrder.created_at.desc())
    if status:
        stmt = stmt.where(PurchaseOrder.status == status)
    return db.scalars(stmt).all()


@router.post("/purchase-orders", response_model=PurchaseOrderOut, tags=["purchase orders"])
def create_po(body: PurchaseOrderIn, db: Session = Depends(get_db), p: Principal = Depends(require("reviewer"))):
    if db.scalar(select(PurchaseOrder).where(PurchaseOrder.po_number == body.po_number)):
        raise HTTPException(409, "PO number already exists")
    from ..services.vendors import resolve_vendor
    vendor = resolve_vendor(db, body.vendor_name)
    po = PurchaseOrder(
        po_number=body.po_number, vendor_name=body.vendor_name, total=body.total,
        currency=body.currency.upper(), description=body.description, lines=body.lines,
        vendor_id=vendor.id if vendor else None)
    db.add(po)
    audit(db, "po_created", None, p.email, po=body.po_number)
    db.commit()
    return po


@router.patch("/purchase-orders/{po_id}", response_model=PurchaseOrderOut, tags=["purchase orders"])
def update_po(po_id: str, body: dict, db: Session = Depends(get_db), p: Principal = Depends(require("reviewer"))):
    po = db.get(PurchaseOrder, po_id)
    if not po:
        raise HTTPException(404, "PO not found")
    for k in ("vendor_name", "total", "currency", "description", "status", "lines"):
        if k in body:
            setattr(po, k, body[k])
    audit(db, "po_updated", None, p.email, po=po.po_number)
    db.commit()
    return po


@router.delete("/purchase-orders/{po_id}", tags=["purchase orders"])
def delete_po(po_id: str, db: Session = Depends(get_db), p: Principal = Depends(require("approver"))):
    po = db.get(PurchaseOrder, po_id)
    if po:
        for inv in db.scalars(select(Invoice).where(Invoice.purchase_order_id == po.id)).all():
            inv.purchase_order_id = None
        db.delete(po)
        audit(db, "po_deleted", None, p.email, po=po.po_number)
        db.commit()
    return {"ok": True}
