from __future__ import annotations

from ..db import Invoice
from ..pipeline import min_confidence
from ..schemas import InvoiceDetail, InvoiceSummary
from ..validation import duplicate_of


def summary(inv: Invoice) -> InvoiceSummary:
    data = InvoiceSummary.model_validate(inv)
    data.min_confidence = round(min_confidence(inv), 3) if inv.confidence else None
    data.issue_count = sum(1 for i in (inv.validation or []) if i["severity"] in ("error", "warning"))
    return data


def detail(inv: Invoice) -> InvoiceDetail:
    data = InvoiceDetail.model_validate(inv)
    data.min_confidence = round(min_confidence(inv), 3) if inv.confidence else None
    data.issue_count = sum(1 for i in (inv.validation or []) if i["severity"] in ("error", "warning"))
    data.duplicate_of = duplicate_of(inv.validation or [])
    return data
