from datetime import date
from types import SimpleNamespace

from app.validation import (check_amounts, check_confidence, check_fields, normalize_invoice_number,
                            normalize_vendor)


def li(q, p, a):
    return {"quantity": q, "unit_price": p, "amount": a}


def codes(issues):
    return {i["code"] for i in issues}


def test_amounts_ok():
    assert not [i for i in check_amounts(100.0, 10.0, 110.0, [li(1, 60, 60), li(2, 20, 40)], 0.01)
                if i["severity"] == "error"]


def test_line_sum_mismatch_is_error():
    issues = check_amounts(100.0, 10.0, 110.0, [li(1, 60, 60), li(1, 30, 30)], 0.01)
    assert "line_sum_mismatch" in codes(issues)


def test_total_mismatch_is_error():
    issues = check_amounts(100.0, 10.0, 120.0, [li(1, 100, 100)], 0.01)
    assert "total_mismatch" in codes(issues)


def test_tolerance_allows_one_cent():
    issues = check_amounts(100.0, 10.0, 110.01, [li(1, 100, 100)], 0.01)
    assert "total_mismatch" not in codes(issues)


def test_tax_inclusive_lines_are_accepted():
    issues = check_amounts(100.0, 10.0, 110.0, [li(1, 110, 110)], 0.01)
    assert "line_sum_mismatch" not in codes(issues)
    assert "lines_include_tax" in codes(issues)


def test_line_math_warning():
    issues = check_amounts(50.0, 0, 50.0, [li(3, 20, 50)], 0.01)
    assert "line_math" in codes(issues)


def test_fields():
    inv = SimpleNamespace(document_type="invoice", vendor_name=None, invoice_number=None, invoice_date=date(2026, 5, 1),
                          due_date=date(2026, 4, 1), currency="XYZ", total=-5.0)
    c = codes(check_fields(inv, today=date(2026, 5, 2)))
    assert {"missing_vendor", "missing_invoice_number", "due_before_invoice", "bad_currency", "negative_total"} <= c


def test_not_an_invoice():
    inv = SimpleNamespace(document_type="other", vendor_name="x", invoice_number="1", invoice_date=None,
                          due_date=None, currency="USD", total=None)
    assert "not_an_invoice" in codes(check_fields(inv))


def test_confidence():
    assert check_confidence({"total": 0.5, "vendor_name": 0.99}, 0.8)[0]["message"].endswith("total.")
    assert check_confidence({"total": 0.95}, 0.8) == []


def test_normalizers():
    assert normalize_vendor("ACME, Inc.") == normalize_vendor("Acme Incorporated") == "acme"
    assert normalize_vendor("Smith & Sons Ltd") == "smith and sons"
    assert normalize_invoice_number("INV-00123") == normalize_invoice_number("inv 00123")
    assert normalize_invoice_number("No. 0042") == "42"
