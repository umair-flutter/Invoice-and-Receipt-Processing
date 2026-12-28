"""Features added on 2026-12-28: comments, anomaly checks, reports, activity log, password change,
stuck-invoice recovery and failed-sync retry."""
from conftest import make_pdf


def _process(client, headers, pdf, name="inv.pdf"):
    r = client.post("/process", headers=headers, files={"file": (name, pdf, "application/pdf")},
                    data={"source": "api"})
    assert r.status_code == 200, r.text
    return r.json()


def _approve(client, admin_headers, inv_id):
    r = client.post(f"/invoices/{inv_id}/approve", headers=admin_headers, json={"sync": False})
    assert r.status_code == 200, r.text
    return r.json()


def test_comments_add_list_delete(client, api_headers, admin_headers):
    inv = _process(client, api_headers, make_pdf("CMT-1", vendor="Comment Vendor Ltd"))
    r = client.post(f"/invoices/{inv['id']}/comments", headers=admin_headers,
                    json={"body": "Is this the March delivery? @@ops@test.com"})
    assert r.status_code == 200, r.text
    cid = r.json()["id"]
    detail = client.get(f"/invoices/{inv['id']}", headers=admin_headers).json()
    assert [c["body"] for c in detail["comments"]] == ["Is this the March delivery? @@ops@test.com"]
    assert client.post(f"/invoices/{inv['id']}/comments", headers=admin_headers, json={"body": ""}).status_code == 422
    assert client.delete(f"/invoices/{inv['id']}/comments/{cid}", headers=admin_headers).json()["ok"]
    assert client.get(f"/invoices/{inv['id']}/comments", headers=admin_headers).json() == []


def test_first_invoice_from_vendor_is_flagged_new(client, api_headers):
    inv = _process(client, api_headers, make_pdf("NEW-1", vendor="Brand New Supplier GmbH"))
    assert any(i["code"] == "new_vendor" and i["severity"] == "info" for i in inv["validation"])


def test_amount_far_above_vendor_usual_is_warned(client, api_headers, admin_headers):
    vendor = "Steady Cleaning Services"
    for n in range(3):
        inv = _process(client, api_headers, make_pdf(f"STD-{n}", vendor=vendor, lines=((1, 100.0 + n),), tax=0))
        _approve(client, admin_headers, inv["id"])
    normal = _process(client, api_headers, make_pdf("STD-9", vendor=vendor, lines=((1, 120.0),), tax=0))
    assert not any(i["code"] == "amount_anomaly" for i in normal["validation"])
    big = _process(client, api_headers, make_pdf("STD-10", vendor=vendor, lines=((1, 5000.0),), tax=0))
    warn = [i for i in big["validation"] if i["code"] == "amount_anomaly"]
    assert warn and warn[0]["severity"] == "warning"
    assert "usual amount" in warn[0]["message"]


def test_spend_report(client, admin_headers):
    r = client.get("/reports/spend", headers=admin_headers)
    assert r.status_code == 200, r.text
    rep = r.json()
    assert rep["currency"] == "USD" and rep["count"] >= 3
    assert rep["total"] == round(sum(v["total"] for v in rep["by_month"]), 2)
    assert any(v["name"] == "Steady Cleaning Services" for v in rep["by_vendor"])
    assert rep["by_vendor"] == sorted(rep["by_vendor"], key=lambda v: -v["total"])
    assert client.get("/reports/spend?date_from=2099-01-01", headers=admin_headers).json()["count"] == 0


def test_activity_log(client, admin_headers, api_headers):
    rows = client.get("/reports/activity?limit=50", headers=admin_headers).json()
    assert rows and {"uploaded", "extracted"} <= {r["action"] for r in rows}
    assert rows[0]["created_at"] >= rows[-1]["created_at"]
    only = client.get("/reports/activity?action=approved", headers=admin_headers).json()
    assert only and all(r["action"] == "approved" for r in only)
    # API key has reviewer rights only; activity needs approver
    assert client.get("/reports/activity", headers=api_headers).status_code == 403


def test_change_password(client, admin_headers):
    client.post("/users", headers=admin_headers,
                json={"email": "pw@test.com", "password": "first-pass-1", "role": "reviewer"})
    tok = client.post("/auth/login", json={"email": "pw@test.com", "password": "first-pass-1"}).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    bad = client.post("/auth/change-password", headers=h,
                      json={"current_password": "nope", "new_password": "second-pass-2"})
    assert bad.status_code == 400
    short = client.post("/auth/change-password", headers=h,
                        json={"current_password": "first-pass-1", "new_password": "x"})
    assert short.status_code == 422
    ok = client.post("/auth/change-password", headers=h,
                     json={"current_password": "first-pass-1", "new_password": "second-pass-2"})
    assert ok.status_code == 200
    assert client.post("/auth/login", json={"email": "pw@test.com", "password": "first-pass-1"}).status_code == 401
    assert client.post("/auth/login", json={"email": "pw@test.com", "password": "second-pass-2"}).status_code == 200


def test_stuck_invoice_is_recovered(client, admin_headers):
    from app import pipeline
    from app.db import Invoice, SessionLocal, Status

    with SessionLocal() as db:
        inv = pipeline.ingest(db, make_pdf("STUCK-1", vendor="Stuck Vendor Inc"), "stuck.pdf", "application/pdf")
        inv.status = Status.PROCESSING  # as if the server died mid-extraction
        db.commit()
        inv_id = inv.id
    assert pipeline.recover_stuck() >= 1
    with SessionLocal() as db:
        got = db.get(Invoice, inv_id)
        assert got.status in (Status.READY, Status.NEEDS_REVIEW)
        assert got.invoice_number == "STUCK-1"


def test_failed_sync_is_retried(client, api_headers, admin_headers, monkeypatch):
    from app.db import Invoice, SessionLocal, Status, set_runtime
    from app.integrations import sync as sync_mod

    inv = _process(client, api_headers, make_pdf("RETRY-1", vendor="Retry Vendor Co"))
    _approve(client, admin_headers, inv["id"])

    class FakeClient:
        def push(self, inv, vendor):
            return "EXT-42"

    with SessionLocal() as db:
        row = db.get(Invoice, inv["id"])
        row.status, row.sync_attempts = Status.FAILED, 1
        set_runtime(db, "accounting_provider", "quickbooks")
        db.commit()
    monkeypatch.setattr(sync_mod, "provider_client", lambda db, provider=None: ("quickbooks", FakeClient()))
    r = client.post("/sync/retry", headers=admin_headers)
    assert r.status_code == 200 and r.json()["synced"] >= 1
    with SessionLocal() as db:
        row = db.get(Invoice, inv["id"])
        assert row.status == Status.SYNCED and row.external_id == "EXT-42"
        set_runtime(db, "accounting_provider", "none")
        db.commit()


def test_anomaly_factor_is_a_runtime_setting(client, admin_headers):
    r = client.put("/settings", headers=admin_headers, json={"anomaly_factor": 4})
    assert r.status_code == 200 and r.json()["anomaly_factor"] == 4
    client.put("/settings", headers=admin_headers, json={"anomaly_factor": 3})
