"""Xero: OAuth2 connect, contact lookup, ACCPAY bill (or ACCPAYCREDIT) creation, file attachment."""
from __future__ import annotations

from urllib.parse import quote, urlencode

import httpx
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import Invoice, Vendor
from ..storage import get_storage
from .oauth import AttachmentError, IntegrationError, access_token, basic_auth, save_tokens

settings = get_settings()
PROVIDER = "xero"
AUTH_URL = "https://login.xero.com/identity/connect/authorize"
TOKEN_URL = "https://identity.xero.com/connect/token"
API = "https://api.xero.com/api.xro/2.0"


def redirect_uri() -> str:
    return f"{settings.backend_url}/integrations/xero/callback"


def authorize_url(state: str) -> str:
    if not settings.xero_client_id:
        raise IntegrationError("XERO_CLIENT_ID is not set")
    return AUTH_URL + "?" + urlencode({
        "response_type": "code", "client_id": settings.xero_client_id, "redirect_uri": redirect_uri(),
        "scope": settings.xero_scopes, "state": state,
    })


def exchange_code(db: Session, code: str) -> None:
    resp = httpx.post(
        TOKEN_URL,
        headers={"Authorization": basic_auth(settings.xero_client_id, settings.xero_client_secret),
                 "Content-Type": "application/x-www-form-urlencoded"},
        data={"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri()},
        timeout=30,
    )
    if resp.status_code != 200:
        raise IntegrationError(f"Xero token exchange failed: {resp.text[:300]}")
    tokens = resp.json()
    conns = httpx.get("https://api.xero.com/connections",
                      headers={"Authorization": f"Bearer {tokens['access_token']}"}, timeout=30).json()
    orgs = [c for c in conns if c.get("tenantType") == "ORGANISATION"] or conns
    if not orgs:
        raise IntegrationError("No Xero organisation was authorised")
    save_tokens(db, PROVIDER, orgs[0]["tenantId"], tokens, tenant_name=orgs[0].get("tenantName"))


class XeroClient:
    def __init__(self, db: Session):
        self.token, self.tenant = access_token(db, PROVIDER, TOKEN_URL, settings.xero_client_id, settings.xero_client_secret)

    def _headers(self, extra: dict | None = None) -> dict:
        return {"Authorization": f"Bearer {self.token}", "Xero-tenant-id": self.tenant,
                "Accept": "application/json", **(extra or {})}

    def _check(self, resp: httpx.Response) -> dict:
        if resp.status_code >= 400:
            try:
                body = resp.json()
                msgs = [m.get("Message") for el in body.get("Elements", []) for m in el.get("ValidationErrors", [])]
                detail = "; ".join(m for m in msgs if m) or body.get("Message") or body.get("Detail") or resp.text
            except ValueError:
                detail = resp.text
            raise IntegrationError(f"Xero error {resp.status_code}: {str(detail)[:500]}")
        return resp.json() if resp.content else {}

    def expense_accounts(self) -> list[dict]:
        resp = httpx.get(f"{API}/Accounts", params={"where": 'Class=="EXPENSE" AND Status=="ACTIVE"'},
                         headers=self._headers(), timeout=30)
        return [{"id": a["Code"], "name": f"{a['Code']} - {a['Name']}", "type": a.get("Type")}
                for a in self._check(resp).get("Accounts", []) if a.get("Code")]

    def existing(self, endpoint: str, key: str, number: str, contact_name: str) -> str | None:
        resp = httpx.get(f"{API}/{endpoint}", params={"where": f'{key}=="{number}"'} if key == "CreditNoteNumber"
                         else {"InvoiceNumbers": number}, headers=self._headers(), timeout=30)
        rows = self._check(resp).get(endpoint, [])
        for r in rows:
            if r.get("Status") in ("DELETED", "VOIDED"):
                continue
            if r.get("Contact", {}).get("Name", "").lower() == contact_name.lower():
                return r.get("InvoiceID") or r.get("CreditNoteID")
        return None

    def push(self, inv: Invoice, vendor: Vendor | None) -> str:
        is_credit = inv.document_type == "credit_note"
        endpoint = "CreditNotes" if is_credit else "Invoices"
        number_key = "CreditNoteNumber" if is_credit else "InvoiceNumber"
        contact_name = (vendor.name if vendor else inv.vendor_name) or "Unknown vendor"
        if inv.invoice_number:
            found = self.existing(endpoint, number_key, inv.invoice_number, contact_name)
            if found:
                return found

        default_code = inv.category or settings.xero_default_account_code
        items = [{"Description": li.description[:4000] or "Item",
                  "Quantity": li.quantity if li.quantity else 1,
                  "UnitAmount": round(li.unit_price if (li.unit_price is not None and li.quantity) else li.amount, 4),
                  "LineAmount": round(abs(li.amount), 2),
                  "AccountCode": li.category or default_code}
                 for li in inv.line_items if li.amount]
        if not items:
            amount = inv.subtotal if inv.subtotal is not None else (inv.total or 0) - (inv.tax or 0)
            items = [{"Description": f"Invoice {inv.invoice_number or ''}", "Quantity": 1,
                      "UnitAmount": round(abs(amount), 2), "AccountCode": default_code}]
        if inv.tax:
            items.append({"Description": "Tax", "Quantity": 1, "UnitAmount": round(abs(inv.tax), 2),
                          "AccountCode": settings.xero_tax_account_code})
        line_total = sum(i.get("LineAmount", i["UnitAmount"] * i["Quantity"]) for i in items)
        diff = round(abs(inv.total or 0) - line_total, 2)
        if abs(diff) >= 0.01:
            items.append({"Description": "Adjustment to match invoice total", "Quantity": 1,
                          "UnitAmount": diff, "AccountCode": default_code})

        contact = {"ContactID": vendor.xero_contact_id} if vendor and vendor.xero_contact_id else {"Name": contact_name}
        doc = {"Type": "ACCPAYCREDIT" if is_credit else "ACCPAY", "Contact": contact,
               "LineAmountTypes": "NoTax", "LineItems": items, "Status": settings.xero_bill_status,
               "Reference": (inv.po_number or "")[:255]}
        if inv.invoice_number:
            doc[number_key] = inv.invoice_number
        if inv.invoice_date:
            doc["Date"] = inv.invoice_date.isoformat()
        if inv.due_date and not is_credit:
            doc["DueDate"] = inv.due_date.isoformat()
        if inv.currency:
            doc["CurrencyCode"] = inv.currency

        resp = httpx.post(f"{API}/{endpoint}", json={endpoint: [doc]},
                          headers=self._headers({"Content-Type": "application/json"}), timeout=60)
        created = self._check(resp)[endpoint][0]
        doc_id = created.get("InvoiceID") or created.get("CreditNoteID")
        if vendor and created.get("Contact", {}).get("ContactID"):
            vendor.xero_contact_id = created["Contact"]["ContactID"]

        data = get_storage().load(inv.file_path)
        att = httpx.post(f"{API}/{endpoint}/{doc_id}/Attachments/{quote(inv.file_name)}", content=data,
                         headers=self._headers({"Content-Type": inv.file_mime}), timeout=120)
        try:
            self._check(att)
        except IntegrationError as exc:
            raise AttachmentError(doc_id, f"Bill created but attaching the file failed: {exc}") from exc
        return doc_id
