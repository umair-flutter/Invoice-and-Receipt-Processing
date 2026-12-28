"""Application settings, loaded from environment variables / .env."""
from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- App ---
    app_name: str = "InvoiceFlow"
    environment: Literal["development", "production", "test"] = "development"
    frontend_url: str = "http://localhost:3000"
    backend_url: str = "http://localhost:8000"
    cors_origins: str = "http://localhost:3000"

    # --- Security ---
    jwt_secret: str = "change-me-in-production"
    jwt_expire_minutes: int = 60 * 12
    api_key: str = "dev-api-key"  # machine key for n8n / scripts (header X-API-Key)
    encryption_key: str = ""  # Fernet key for OAuth tokens; generated from jwt_secret if empty
    admin_email: str = "admin@example.com"
    admin_password: str = "admin123"

    # --- Database ---
    # Local dev: sqlite. Supabase: postgresql+psycopg://postgres:<pw>@db.<ref>.supabase.co:5432/postgres
    database_url: str = "sqlite:///./invoiceflow.db"

    # --- Storage ---
    storage_backend: Literal["local", "supabase"] = "local"
    local_storage_dir: str = "./storage"
    supabase_url: str = ""
    supabase_service_key: str = ""
    supabase_bucket: str = "invoices"

    # --- Extraction ---
    llm_provider: Literal["anthropic", "openai", "mock"] = "anthropic"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-opus-5-5"
    anthropic_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o"
    max_pages: int = 10
    min_text_chars: int = 80  # below this a PDF is treated as scanned

    # --- Validation / workflow ---
    amount_tolerance: float = 0.01
    low_confidence_threshold: float = 0.80   # highlight fields below this
    auto_approve_enabled: bool = True
    auto_approve_min_confidence: float = 0.92
    auto_approve_max_total: float = 5000.0   # never auto-approve above this
    auto_sync_on_approve: bool = True
    po_match_tolerance_pct: float = 2.0
    default_currency: str = "USD"

    # --- Accounting integrations ---
    accounting_provider: Literal["quickbooks", "xero", "none"] = "quickbooks"
    qbo_client_id: str = ""
    qbo_client_secret: str = ""
    qbo_environment: Literal["sandbox", "production"] = "sandbox"
    qbo_default_expense_account_id: str = ""  # used when no category is set
    qbo_tax_account_id: str = ""               # tax is posted as its own line
    xero_client_id: str = ""
    xero_client_secret: str = ""
    xero_scopes: str = "openid profile email offline_access accounting.transactions accounting.contacts accounting.settings accounting.attachments"
    xero_default_account_code: str = "400"
    xero_tax_account_code: str = "820"
    xero_bill_status: Literal["DRAFT", "SUBMITTED", "AUTHORISED"] = "DRAFT"

    # --- Email inbox (built-in IMAP poller, alternative to n8n) ---
    imap_enabled: bool = False
    imap_host: str = ""
    imap_port: int = 993
    imap_user: str = ""
    imap_password: str = ""
    imap_folder: str = "INBOX"
    imap_poll_seconds: int = 120
    allowed_sender_domains: str = ""  # comma list; empty = accept all

    # --- Notifications / reminders ---
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "invoices@example.com"
    reminder_recipients: str = ""  # comma list
    reminder_days_before_due: int = 3
    reminder_check_hours: int = 12
    sync_retry_minutes: int = 30         # retry FAILED syncs automatically
    sync_max_attempts: int = 5

    # --- Fraud / anomaly checks ---
    anomaly_min_history: int = 3          # approved invoices needed before amounts are compared
    anomaly_factor: float = 3.0           # warn when total > factor x the vendor's median

    # --- Serverless (Vercel) ---
    # Process uploads inside the request instead of a background task, and create the
    # database + admin user at import time (serverless platforms may skip lifespan events).
    serverless: bool = False
    slack_webhook_url: str = ""

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    return Settings()
