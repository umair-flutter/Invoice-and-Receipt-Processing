"""Database models (SQLAlchemy 2.0). Works on SQLite (local dev) and Supabase Postgres."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Any, Iterator, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker

from .config import get_settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


# ---------------------------------------------------------------------------
# Status flow
#   NEW -> PROCESSING -> NEEDS_REVIEW | READY
#   READY/NEEDS_REVIEW -> PENDING_APPROVAL (approval chain) -> APPROVED -> SYNCED | FAILED
#   any open state -> REJECTED ;  extraction crash -> ERROR
# ---------------------------------------------------------------------------
class Status:
    NEW = "NEW"
    PROCESSING = "PROCESSING"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    READY = "READY"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    SYNCED = "SYNCED"
    FAILED = "FAILED"
    REJECTED = "REJECTED"
    ERROR = "ERROR"

    ALL = [NEW, PROCESSING, NEEDS_REVIEW, READY, PENDING_APPROVAL, APPROVED, SYNCED, FAILED, REJECTED, ERROR]
    EDITABLE = {NEEDS_REVIEW, READY, PENDING_APPROVAL, FAILED, ERROR}
    APPROVABLE = {NEEDS_REVIEW, READY, PENDING_APPROVAL}


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255), default="")
    role: Mapped[str] = mapped_column(String(32), default="reviewer")  # admin | approver | reviewer | viewer
    password_hash: Mapped[str] = mapped_column(String(255))
    approval_limit: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # max total this user may approve
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Vendor(Base):
    __tablename__ = "vendors"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(255))
    normalized_name: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    aliases: Mapped[list] = mapped_column(JSON, default=list)
    email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    tax_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    default_category: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    default_category_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    category_stats: Mapped[dict] = mapped_column(JSON, default=dict)  # {category_id: {"name":..,"count":..}}
    extraction_hints: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # learned from corrections
    qbo_vendor_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    xero_contact_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    invoice_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    po_number: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    vendor_name: Mapped[str] = mapped_column(String(255))
    vendor_id: Mapped[Optional[str]] = mapped_column(ForeignKey("vendors.id"), nullable=True)
    total: Mapped[float] = mapped_column(Float)
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | matched | closed
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    lines: Mapped[list] = mapped_column(JSON, default=list)
    billed_amount: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Invoice(Base):
    __tablename__ = "invoices"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    status: Mapped[str] = mapped_column(String(24), default=Status.NEW, index=True)

    # source
    source: Mapped[str] = mapped_column(String(16), default="upload")  # upload | email | api
    source_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    source_subject: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    file_name: Mapped[str] = mapped_column(String(500))
    file_path: Mapped[str] = mapped_column(String(500))
    file_mime: Mapped[str] = mapped_column(String(100))
    file_hash: Mapped[str] = mapped_column(String(64), index=True)
    page_count: Mapped[int] = mapped_column(Integer, default=1)

    # extraction
    extraction_method: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)  # text | vision | mock
    document_type: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    vendor_id: Mapped[Optional[str]] = mapped_column(ForeignKey("vendors.id"), nullable=True)
    vendor_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    vendor_address: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    vendor_tax_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    invoice_number: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    invoice_number_normalized: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    invoice_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    due_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    currency: Mapped[Optional[str]] = mapped_column(String(3), nullable=True)
    subtotal: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    tax: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    total: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    po_number: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    payment_terms: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    category: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    category_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    category_source: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)  # learned | manual | default
    confidence: Mapped[dict] = mapped_column(JSON, default=dict)
    raw_extraction: Mapped[dict] = mapped_column(JSON, default=dict)
    validation: Mapped[list] = mapped_column(JSON, default=list)  # [{code, severity, field, message}]
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # matching / approval
    purchase_order_id: Mapped[Optional[str]] = mapped_column(ForeignKey("purchase_orders.id"), nullable=True)
    required_approval_levels: Mapped[int] = mapped_column(Integer, default=1)
    approved_by: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    auto_approved: Mapped[bool] = mapped_column(Boolean, default=False)

    # sync
    external_provider: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    external_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    sync_attempts: Mapped[int] = mapped_column(Integer, default=0)

    # payments / reminders
    payment_status: Mapped[str] = mapped_column(String(16), default="unpaid")  # unpaid | paid
    paid_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    reminder_sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    line_items: Mapped[list["LineItem"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan", order_by="LineItem.position"
    )
    approvals: Mapped[list["Approval"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan", order_by="Approval.created_at"
    )
    comments: Mapped[list["Comment"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan", order_by="Comment.created_at"
    )


class LineItem(Base):
    __tablename__ = "line_items"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    description: Mapped[str] = mapped_column(Text, default="")
    quantity: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    unit_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    amount: Mapped[float] = mapped_column(Float, default=0.0)
    category: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    invoice: Mapped[Invoice] = relationship(back_populates="line_items")


class ApprovalRule(Base):
    __tablename__ = "approval_rules"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(255))
    level: Mapped[int] = mapped_column(Integer, default=1)
    min_amount: Mapped[float] = mapped_column(Float, default=0.0)
    approver_role: Mapped[str] = mapped_column(String(32), default="approver")  # role that may sign this level
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Approval(Base):
    __tablename__ = "approvals"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    user_email: Mapped[str] = mapped_column(String(255))
    level: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(16))  # approved | rejected
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    invoice: Mapped[Invoice] = relationship(back_populates="approvals")


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    invoice_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    actor: Mapped[str] = mapped_column(String(255), default="system")
    action: Mapped[str] = mapped_column(String(64))
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class Comment(Base):
    """Team discussion on an invoice ("is this the March or April delivery?")."""
    __tablename__ = "comments"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    user_email: Mapped[str] = mapped_column(String(255))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    invoice: Mapped[Invoice] = relationship(back_populates="comments")


class Integration(Base):
    __tablename__ = "integrations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    provider: Mapped[str] = mapped_column(String(16), unique=True)  # quickbooks | xero
    tenant_id: Mapped[str] = mapped_column(String(128))  # QBO realmId / Xero tenantId
    tenant_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    access_token: Mapped[str] = mapped_column(Text)   # encrypted
    refresh_token: Mapped[str] = mapped_column(Text)  # encrypted
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    connected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AppSetting(Base):
    """Runtime-editable settings (thresholds etc.) that override env defaults."""
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)


# ---------------------------------------------------------------------------
settings = get_settings()
_connect_args = {"check_same_thread": False} if settings.is_sqlite else {}
engine = create_engine(settings.database_url, connect_args=_connect_args, pool_pre_ping=True)

if settings.is_sqlite:
    @event.listens_for(engine, "connect")
    def _sqlite_fk(dbapi_conn, _):  # pragma: no cover
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def init_db() -> None:
    Base.metadata.create_all(engine)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# runtime settings -----------------------------------------------------------
RUNTIME_KEYS = {
    "auto_approve_enabled",
    "auto_approve_min_confidence",
    "auto_approve_max_total",
    "auto_sync_on_approve",
    "low_confidence_threshold",
    "amount_tolerance",
    "po_match_tolerance_pct",
    "reminder_days_before_due",
    "accounting_provider",
    "anomaly_factor",
}


def get_runtime(db: Session, key: str):
    row = db.get(AppSetting, key)
    if row is not None:
        return row.value
    return getattr(get_settings(), key)


def all_runtime(db: Session) -> dict:
    return {k: get_runtime(db, k) for k in sorted(RUNTIME_KEYS)}


def set_runtime(db: Session, key: str, value) -> None:
    if key not in RUNTIME_KEYS:
        raise KeyError(key)
    row = db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=value))
    else:
        row.value = value


def audit(db: Session, action: str, invoice_id: str | None = None, actor: str = "system", **details) -> None:
    db.add(AuditLog(invoice_id=invoice_id, actor=actor, action=action, details=details))
