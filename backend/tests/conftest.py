import io
import os
import sys
import tempfile
from pathlib import Path

_tmp = tempfile.mkdtemp(prefix="invoiceflow-test-")
os.environ.update({
    "ENVIRONMENT": "test",
    "DATABASE_URL": f"sqlite:///{_tmp}/test.db",
    "LOCAL_STORAGE_DIR": f"{_tmp}/storage",
    "STORAGE_BACKEND": "local",
    "LLM_PROVIDER": "mock",
    "ANTHROPIC_API_KEY": "",
    "OPENAI_API_KEY": "",
    "API_KEY": "test-key",
    "ADMIN_EMAIL": "admin@test.com",
    "ADMIN_PASSWORD": "admin-pass-123",
    "ACCOUNTING_PROVIDER": "none",
    "AUTO_APPROVE_ENABLED": "false",
    "SLACK_WEBHOOK_URL": "",
    "SMTP_HOST": "",
})
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


def make_pdf(number="INV-1001", vendor="Northwind Office Supplies Inc", lines=((2, 50.0), (1, 25.5)),
             tax=10.0, total=None, po=None) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFont("Courier", 10)
    y = 800
    def put(s):
        nonlocal y
        c.drawString(40, y, s)
        y -= 16
    put(vendor)
    put("120 Market St, San Francisco")
    put(f"Invoice No: {number}")
    put("Invoice Date: 2026-10-01")
    put("Due Date: 2026-10-31")
    if po:
        put(f"PO Number: {po}")
    put("")
    sub = 0.0
    for i, (q, p) in enumerate(lines):
        amt = round(q * p, 2)
        sub += amt
        put(f"Item {i + 1} widget      {q}      ${p:.2f}      ${amt:.2f}")
    sub = round(sub, 2)
    put(f"Subtotal: ${sub:.2f}")
    put(f"Tax: ${tax:.2f}")
    put(f"Total Due: ${(total if total is not None else sub + tax):.2f}")
    c.showPage()
    c.save()
    return buf.getvalue()


@pytest.fixture(scope="session")
def client():
    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def admin_headers(client):
    r = client.post("/auth/login", json={"email": "admin@test.com", "password": "admin-pass-123"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture
def api_headers():
    return {"X-API-Key": "test-key"}
