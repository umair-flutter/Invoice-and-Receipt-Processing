"""Pydantic schemas: the strict LLM extraction contract and the API request/response models."""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

# ---------------------------------------------------------------------------
# 1. LLM extraction schema (strict: every field required, no extra keys).
#    Optional values are expressed as nullable, so the JSON schema stays strict.
#    Numeric bounds are enforced after parsing (structured outputs ignore them).
# ---------------------------------------------------------------------------
DocumentType = Literal["invoice", "receipt", "credit_note", "statement", "other"]


class ExtractedLineItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: str
    quantity: Optional[float]
    unit_price: Optional[float]
    amount: float


class FieldConfidence(BaseModel):
    """Confidence 0-1 for each extracted field."""
    model_config = ConfigDict(extra="forbid")
    document_type: float
    vendor_name: float
    invoice_number: float
    invoice_date: float
    due_date: float
    currency: float
    subtotal: float
    tax: float
    total: float
    po_number: float
    line_items: float


class ExtractionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_type: DocumentType
    vendor_name: Optional[str]
    vendor_address: Optional[str]
    vendor_tax_id: Optional[str]
    invoice_number: Optional[str]
    invoice_date: Optional[str] = Field(description="ISO date YYYY-MM-DD")
    due_date: Optional[str] = Field(description="ISO date YYYY-MM-DD")
    currency: Optional[str] = Field(description="ISO 4217 code, e.g. USD")
    subtotal: Optional[float]
    tax: Optional[float]
    total: Optional[float]
    po_number: Optional[str]
    payment_terms: Optional[str]
    line_items: list[ExtractedLineItem]
    confidence: FieldConfidence
    notes: Optional[str] = Field(description="Anything unusual a reviewer should know")


CONFIDENCE_FIELDS = list(FieldConfidence.model_fields.keys())

# ---------------------------------------------------------------------------
# 2. API models
# ---------------------------------------------------------------------------


class LineItemIn(BaseModel):
    description: str = ""
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    amount: float = 0.0
    category: Optional[str] = None


class LineItemOut(LineItemIn):
    model_config = ConfigDict(from_attributes=True)
    id: str
    position: int


class ValidationIssue(BaseModel):
    code: str
    severity: Literal["error", "warning", "info"]
    field: Optional[str] = None
    message: str
    ref: Optional[str] = None  # e.g. id of the invoice this duplicates


class ApprovalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    user_email: str
    level: int
    action: str
    comment: Optional[str]
    created_at: datetime


class InvoiceSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    status: str
    source: str
    file_name: str
    document_type: Optional[str]
    vendor_name: Optional[str]
    invoice_number: Optional[str]
    invoice_date: Optional[date]
    due_date: Optional[date]
    currency: Optional[str]
    total: Optional[float]
    category_name: Optional[str]
    payment_status: str
    external_id: Optional[str]
    min_confidence: Optional[float] = None
    issue_count: int = 0
    created_at: datetime


class CommentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    user_email: str
    body: str
    created_at: datetime


class InvoiceDetail(InvoiceSummary):
    source_email: Optional[str]
    source_subject: Optional[str]
    file_mime: str
    page_count: int
    extraction_method: Optional[str]
    vendor_id: Optional[str]
    vendor_address: Optional[str]
    vendor_tax_id: Optional[str]
    subtotal: Optional[float]
    tax: Optional[float]
    po_number: Optional[str]
    payment_terms: Optional[str]
    category: Optional[str]
    category_source: Optional[str]
    confidence: dict
    validation: list[ValidationIssue]
    notes: Optional[str]
    error: Optional[str]
    purchase_order_id: Optional[str]
    required_approval_levels: int
    approved_by: Optional[str]
    approved_at: Optional[datetime]
    auto_approved: bool
    external_provider: Optional[str]
    synced_at: Optional[datetime]
    paid_at: Optional[datetime]
    line_items: list[LineItemOut]
    approvals: list[ApprovalOut]
    comments: list[CommentOut] = []
    duplicate_of: Optional[str] = None


class InvoiceUpdate(BaseModel):
    """Fields a reviewer may correct. Omitted fields are left unchanged."""
    document_type: Optional[str] = None
    vendor_name: Optional[str] = None
    vendor_address: Optional[str] = None
    vendor_tax_id: Optional[str] = None
    invoice_number: Optional[str] = None
    invoice_date: Optional[date] = None
    due_date: Optional[date] = None
    currency: Optional[str] = None
    subtotal: Optional[float] = None
    tax: Optional[float] = None
    total: Optional[float] = None
    po_number: Optional[str] = None
    payment_terms: Optional[str] = None
    category: Optional[str] = None
    category_name: Optional[str] = None
    notes: Optional[str] = None
    line_items: Optional[list[LineItemIn]] = None


class ApproveRequest(BaseModel):
    comment: Optional[str] = None
    override_duplicate: bool = False
    sync: Optional[bool] = None  # None = use auto_sync_on_approve setting


class RejectRequest(BaseModel):
    reason: str


class BulkAction(BaseModel):
    ids: list[str]
    action: Literal["approve", "reject", "sync", "reprocess", "mark_paid", "delete"]
    reason: Optional[str] = None


class LoginRequest(BaseModel):
    email: str
    password: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=128)


class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=4000)


class UserCreate(BaseModel):
    email: str
    name: str = ""
    password: str
    role: Literal["admin", "approver", "reviewer", "viewer"] = "reviewer"
    approval_limit: Optional[float] = None


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    email: str
    name: str
    role: str
    approval_limit: Optional[float]
    is_active: bool


class VendorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    aliases: list
    email: Optional[str]
    tax_id: Optional[str]
    default_category: Optional[str]
    default_category_name: Optional[str]
    category_stats: dict
    invoice_count: int
    qbo_vendor_id: Optional[str]
    xero_contact_id: Optional[str]


class VendorUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    tax_id: Optional[str] = None
    default_category: Optional[str] = None
    default_category_name: Optional[str] = None
    extraction_hints: Optional[str] = None
    aliases: Optional[list[str]] = None


class PurchaseOrderIn(BaseModel):
    po_number: str
    vendor_name: str
    total: float
    currency: str = "USD"
    description: Optional[str] = None
    lines: list[dict] = []


class PurchaseOrderOut(PurchaseOrderIn):
    model_config = ConfigDict(from_attributes=True)
    id: str
    status: str
    billed_amount: float
    created_at: datetime


class ApprovalRuleIn(BaseModel):
    name: str
    level: int = 1
    min_amount: float = 0.0
    approver_role: Literal["admin", "approver", "reviewer"] = "approver"
    is_active: bool = True


class ApprovalRuleOut(ApprovalRuleIn):
    model_config = ConfigDict(from_attributes=True)
    id: str
