"""End-to-end API flow with the mock extractor (no LLM / accounting calls)."""
from conftest import make_pdf


def _process(client, headers, pdf, name="inv.pdf"):
    return client.post("/process", headers=headers, files={"file": (name, pdf, "application/pdf")},
                       data={"source": "api"})


def test_health(client):
    assert client.get("/health").json()["ok"] is True


def test_auth_required(client):
    assert client.get("/invoices").status_code == 401
    assert client.get("/invoices", headers={"X-API-Key": "wrong"}).status_code == 401


def test_process_extracts_and_validates(client, api_headers):
    r = _process(client, api_headers, make_pdf("INV-2001"))
    assert r.status_code == 200, r.text
    inv = r.json()
    assert inv["invoice_number"] == "INV-2001"
    assert inv["vendor_name"].startswith("Northwind")
    assert inv["total"] == 135.5
    assert len(inv["line_items"]) == 2
    assert inv["status"] in ("READY", "NEEDS_REVIEW")
    assert not [i for i in inv["validation"] if i["severity"] == "error"]


def test_same_file_twice_is_blocked(client, api_headers):
    pdf = make_pdf("INV-3001")
    assert _process(client, api_headers, pdf).status_code == 200
    r = _process(client, api_headers, pdf, "again.pdf")
    assert r.status_code == 409
    assert "invoice_id" in r.json()["detail"]


def test_same_invoice_number_different_file_is_flagged(client, api_headers):
    _process(client, api_headers, make_pdf("INV-4001"))
    r = _process(client, api_headers, make_pdf("INV-4001", lines=((2, 50.0), (1, 25.5)), tax=10.0, total=135.5, po="X1"))
    inv = r.json()
    assert inv["status"] == "NEEDS_REVIEW"
    assert any(i["code"] == "duplicate" for i in inv["validation"])
    assert inv["duplicate_of"]


def test_bad_totals_go_to_review(client, api_headers):
    inv = _process(client, api_headers, make_pdf("INV-5001", total=999.0)).json()
    assert inv["status"] == "NEEDS_REVIEW"
    assert any(i["code"] == "total_mismatch" for i in inv["validation"])


def test_review_edit_and_approve(client, api_headers, admin_headers):
    inv = _process(client, api_headers, make_pdf("INV-6001", total=999.0)).json()
    # approving with errors is refused
    r = client.post(f"/invoices/{inv['id']}/approve", headers=admin_headers, json={})
    assert r.status_code == 422
    # reviewer fixes the total
    r = client.patch(f"/invoices/{inv['id']}", headers=admin_headers, json={"total": 135.5})
    assert r.status_code == 200, r.text
    fixed = r.json()
    assert fixed["status"] in ("READY", "NEEDS_REVIEW")
    assert fixed["confidence"]["total"] == 1.0
    r = client.post(f"/invoices/{inv['id']}/approve", headers=admin_headers, json={"sync": False})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "APPROVED"
    # vendor learned + audit trail written
    actions = [a["action"] for a in client.get(f"/invoices/{inv['id']}/audit", headers=admin_headers).json()]
    assert "edited" in actions and "approved" in actions


def test_api_key_cannot_approve(client, api_headers):
    inv = _process(client, api_headers, make_pdf("INV-7001")).json()
    r = client.post(f"/invoices/{inv['id']}/approve", headers=api_headers, json={})
    assert r.status_code == 403


def test_approval_chain_by_amount(client, api_headers, admin_headers):
    # two levels for invoices >= 100
    client.post("/approval-rules", headers=admin_headers,
                json={"name": "Manager", "level": 1, "min_amount": 100, "approver_role": "approver"})
    client.post("/approval-rules", headers=admin_headers,
                json={"name": "Director", "level": 2, "min_amount": 100, "approver_role": "admin"})
    client.post("/users", headers=admin_headers,
                json={"email": "manager@test.com", "password": "manager-pass", "role": "approver"})
    mgr = client.post("/auth/login", json={"email": "manager@test.com", "password": "manager-pass"}).json()["token"]
    mgr_headers = {"Authorization": f"Bearer {mgr}"}

    inv = _process(client, api_headers, make_pdf("INV-8001")).json()
    assert inv["required_approval_levels"] == 2
    r = client.post(f"/invoices/{inv['id']}/approve", headers=mgr_headers, json={"sync": False})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "PENDING_APPROVAL"
    # manager cannot sign level 2
    assert client.post(f"/invoices/{inv['id']}/approve", headers=mgr_headers, json={}).status_code == 403
    r = client.post(f"/invoices/{inv['id']}/approve", headers=admin_headers, json={"sync": False})
    assert r.json()["status"] == "APPROVED"
    for rule in client.get("/approval-rules", headers=admin_headers).json():
        client.delete(f"/approval-rules/{rule['id']}", headers=admin_headers)


def test_po_matching(client, api_headers, admin_headers):
    client.post("/purchase-orders", headers=admin_headers,
                json={"po_number": "PO-7788", "vendor_name": "Northwind Office Supplies Inc", "total": 135.5})
    inv = _process(client, api_headers, make_pdf("INV-9001", po="PO-7788")).json()
    assert inv["purchase_order_id"]
    assert any(i["code"] == "po_matched" for i in inv["validation"])


def test_list_stats_export(client, admin_headers):
    r = client.get("/invoices?status=NEEDS_REVIEW,READY", headers=admin_headers)
    assert r.status_code == 200 and r.json()["total"] >= 1
    assert client.get("/invoices/stats", headers=admin_headers).json()["processed_this_month"] >= 1
    csv = client.get("/invoices/export?format=csv", headers=admin_headers)
    assert csv.status_code == 200 and "vendor_name" in csv.text
    xlsx = client.get("/invoices/export?format=xlsx", headers=admin_headers)
    assert xlsx.status_code == 200 and xlsx.content[:2] == b"PK"


def test_file_token_flow(client, api_headers, admin_headers):
    inv = _process(client, api_headers, make_pdf("INV-9101")).json()
    tok = client.get(f"/invoices/{inv['id']}/file-token", headers=admin_headers).json()["token"]
    r = client.get(f"/invoices/{inv['id']}/file?token={tok}")
    assert r.status_code == 200 and r.content[:4] == b"%PDF"


def test_reject_and_reupload_allowed(client, api_headers, admin_headers):
    pdf = make_pdf("INV-9201")
    inv = _process(client, api_headers, pdf).json()
    assert client.post(f"/invoices/{inv['id']}/reject", headers=admin_headers,
                       json={"reason": "wrong company"}).json()["status"] == "REJECTED"
    assert _process(client, api_headers, pdf, "again.pdf").status_code == 200


def test_vendor_category_learning(client, api_headers, admin_headers):
    inv = _process(client, api_headers, make_pdf("INV-9301", vendor="Learning Vendor Co")).json()
    client.patch(f"/invoices/{inv['id']}", headers=admin_headers, json={"category": "77", "category_name": "Office"})
    client.post(f"/invoices/{inv['id']}/approve", headers=admin_headers, json={"sync": False})
    nxt = _process(client, api_headers, make_pdf("INV-9302", vendor="Learning Vendor Co")).json()
    assert nxt["category"] == "77" and nxt["category_source"] == "learned"
