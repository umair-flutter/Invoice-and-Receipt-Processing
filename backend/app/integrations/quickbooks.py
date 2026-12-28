"""QuickBooks Online: OAuth2 connect, vendor lookup/create, Bill (or VendorCredit) creation, PDF attachment."""
from __future__ import annotations

import json
from urllib.parse import urlencode

import httpx
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import Invoice, Vendor
from ..storage import get_storage
from .oauth import AttachmentError, IntegrationError, access_token, basic_auth, save_tokens

settings = get_settings()
PROVIDER = "quickbooks"
AUTH_URL = "https://appcenter.intuit.com/connect/oauth2"
TOKEN_URL = "https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer"
SCOPE = "com.intuit.quickbooks.accounting"
MINOR_VERSION = "75"


def api_base() -> str:
    host = "sandbox-quickbooks.api.intuit.com" if settings.qbo_environment == "sandbox" else "quickbooks.api.intuit.com"
    return f"https://{host}/v3/company"


def redirect_uri() -> str:
    return f"{settings.backend_url}/integrations/quickbooks/callback"


def authorize_url(state: str) -> str:
    if not settings.qbo_client_id:
        raise IntegrationError("QBO_CLIENT_ID is not set")
    return AUTH_URL + "?" + urlencode({
        "client_id": settings.qbo_client_id, "response_type": "code", "scope": SCOPE,
        "redirect_uri": redirect_uri(), "state": state,
    })


def exchange_code(db: Session, code: str, realm_id: str) -> None:
    resp = httpx.post(
        TOKEN_URL,
        headers={"Authorization": basic_auth(settings.qbo_client_id, settings.qbo_client_secret),
                 "Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"},
        data={"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri()},
        timeout=30,
    )
    if resp.status_code != 200:
        raise IntegrationError(f"QuickBooks token exchange failed: {resp.text[:300]}")
    save_tokens(db, PROVIDER, realm_id, resp.json(), tenant_name=f"QBO company {realm_id}")


class QBOClient:
    def __init__(self, db: Session):
        self.db = db
        self.token, self.realm = access_token(db, PROVIDER, TOKEN_URL, settings.qbo_client_id, settings.qbo_client_secret)
        self.base = f"{api_base()}/{self.realm}"

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}

    def _check(self, resp: httpx.Response) -> dict:
        if resp.status_code >= 400:
            try:
                errs = resp.json().get("Fault", {}).get("Error", [])
                detail = "; ".join(f"{e.get('Message')}: {e.get('Detail')}" for e in errs) or resp.text
            except ValueError:
                detail = resp.text
            raise IntegrationError(f"QuickBooks error {resp.status_code}: {detail[:500]}")
        return resp.json()

    def query(self, q: str) -> dict:
        resp = httpx.get(f"{self.base}/query", params={"query": q, "minorversion": MINOR_VERSION},
                         headers=self._headers(), timeout=30)
        return self._check(resp).get("QueryResponse", {})

    def post(self, entity: str, body: dict) -> dict:
        resp = httpx.post(f"{self.base}/{entity}", params={"minorversion": MINOR_VERSION},
                          headers={**self._headers(), "Content-Type": "application/json"}, json=body, timeout=60)
        return self._check(resp)

    # --- lookups -------------------------------------------------------------
    @staticmethod
    def _esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("'", "\\'")

    def expense_accounts(self) -> list[dict]:
        rows = self.query("select Id, Name, AccountType from Account where Classification = 'Expense' "
                          "and Active = true MAXRESULTS 1000").get("Account", [])
        return [{"id": a["Id"], "name": a["Name"], "type": a.get("AccountType")} for a in rows]

    def find_or_create_vendor(self, vendor: Vendor | None, name: str) -> str:
        if vendor and vendor.qbo_vendor_id:
            return vendor.qbo_vendor_id
        display = name.strip()[:100]
        found = self.query(f"select Id from Vendor where DisplayName = '{self._esc(display)}'").get("Vendor", [])
        if found:
            vid = found[0]["Id"]
        else:
            body = {"DisplayName": display, "CompanyName": display}
            if vendor and vendor.tax_id:
                body["TaxIdentifier"] = vendor.tax_id
            try:
                vid = self.post("vendor", body)["Vendor"]["Id"]
            except IntegrationError as exc:
                if "Duplicate Name" not in str(exc):
                    raise
                # name is taken by a customer/employee: QBO names are unique across lists
                vid = self.post("vendor", {**body, "DisplayName": f"{display[:90]} (Vendor)"})["Vendor"]["Id"]
        if vendor:
            vendor.qbo_vendor_id = vid
        return vid

    def existing_bill(self, entity: str, doc_number: str, vendor_id: str) -> str | None:
        """Idempotency: never create the same bill twice (e.g. after a timeout + retry)."""
        rows = self.query(f"select Id, VendorRef from {entity} where DocNumber = '{self._esc(doc_number)}'").get(entity, [])
        for r in rows:
            if r.get("VendorRef", {}).get("value") == vendor_id:
                return r["Id"]
        return None

    def attach(self, entity: str, entity_id: str, filename: str, data: bytes, mime: str) -> None:
        meta = {"AttachableRef": [{"EntityRef": {"type": entity, "value": entity_id}}],
                "FileName": filename, "ContentType": mime}
        files = {
            "file_metadata_01": ("attachment.json", json.dumps(meta), "application/json"),
            "file_content_01": (filename, data, mime),
        }
        resp = httpx.post(f"{self.base}/upload", params={"minorversion": MINOR_VERSION},
                          headers=self._headers(), files=files, timeout=120)
        self._check(resp)

    # --- bill ------------------------------------------------------------------
    def push(self, inv: Invoice, vendor: Vendor | None) -> str:
        entity = "VendorCredit" if inv.document_type == "credit_note" else "Bill"
        vendor_id = self.find_or_create_vendor(vendor, inv.vendor_name or "Unknown vendor")
        doc_number = (inv.invoice_number or "")[:21]  # QBO DocNumber max length 21

        if doc_number:
            existing = self.existing_bill(entity, doc_number, vendor_id)
            if existing:
                return existing

        default_acct = inv.category or settings.qbo_default_expense_account_id
        if not default_acct:
            raise IntegrationError("No expense account: pick a category or set QBO_DEFAULT_EXPENSE_ACCOUNT_ID")

        def line(amount: float, desc: str, acct: str) -> dict:
            return {"DetailType": "AccountBasedExpenseLineDetail", "Amount": round(abs(amount), 2),
                    "Description": desc[:4000],
                    "AccountBasedExpenseLineDetail": {"AccountRef": {"value": acct}}}

        lines = [line(li.amount, li.description, li.category or default_acct) for li in inv.line_items if li.amount]
        if not lines:
            lines = [line(inv.subtotal if inv.subtotal is not None else (inv.total or 0) - (inv.tax or 0),
                          f"Invoice {inv.invoice_number or ''}", default_acct)]
        if inv.tax:
            lines.append(line(inv.tax, "Tax", settings.qbo_tax_account_id or default_acct))
        # make the bill total match the document exactly (rounding / approved discrepancies)
        diff = round(abs(inv.total or 0) - sum(l["Amount"] for l in lines), 2)
        if abs(diff) >= 0.01:
            if diff < 0:
                raise IntegrationError(f"Lines exceed the invoice total by {-diff:.2f}; fix the amounts first")
            lines.append(line(diff, "Adjustment to match invoice total", default_acct))

        body: dict = {"VendorRef": {"value": vendor_id}, "Line": lines,
                      "PrivateNote": f"Imported by InvoiceFlow ({inv.id})"[:4000]}
        if doc_number:
            body["DocNumber"] = doc_number
        if inv.invoice_date:
            body["TxnDate"] = inv.invoice_date.isoformat()
        if inv.due_date and entity == "Bill":
            body["DueDate"] = inv.due_date.isoformat()
        if inv.currency and inv.currency != settings.default_currency:
            body["CurrencyRef"] = {"value": inv.currency}  # requires multicurrency enabled in QBO

        created = self.post(entity.lower(), body)[entity]
        try:
            data = get_storage().load(inv.file_path)
            self.attach(entity, created["Id"], inv.file_name, data, inv.file_mime)
        except IntegrationError as exc:
            # bill exists; surface the attachment problem but keep the bill id
            raise AttachmentError(created["Id"], f"Bill created but attaching the file failed: {exc}") from exc
        return created["Id"]
