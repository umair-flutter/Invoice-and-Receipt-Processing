"""Generate fake invoices in different layouts + ground truth, for accuracy testing.

    python -m scripts.generate_samples --count 30 --out samples

Creates text PDFs in 5 layouts, a few "scanned" JPEG photos (rotated, noisy) and samples/truth.json.
Some invoices are deliberately broken (totals that do not add up) to test that they go to review.
"""
from __future__ import annotations

import argparse
import io
import json
import random
from datetime import date, timedelta
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, LETTER
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

VENDORS = [
    ("Northwind Office Supplies Inc", "120 Market St, San Francisco, CA 94105", "USD", "$", 0.0875, "US-94-1234567"),
    ("Blue Ridge Construction LLC", "88 Quarry Rd, Asheville, NC 28801", "USD", "$", 0.07, "US-56-7788990"),
    ("Thames Logistics Ltd", "14 Wharf Lane, London E14 9GE", "GBP", "£", 0.20, "GB 123 4567 89"),
    ("Rheinland Maschinenbau GmbH", "Industriestr. 12, 50667 Köln", "EUR", "€", 0.19, "DE811234567"),
    ("Pacific Freight Co", "9 Harbor Way, Long Beach, CA 90802", "USD", "$", 0.0, None),
    ("Maple Leaf IT Services", "200 King St W, Toronto, ON M5H 3T4", "CAD", "$", 0.13, "CA 12345 6789 RT0001"),
    ("Karachi Steel Traders", "Plot 45, SITE Area, Karachi", "PKR", "Rs", 0.17, "NTN 1234567-8"),
    ("Sunrise Catering Services", "45 Elm Ave, Austin, TX 78701", "USD", "$", 0.0825, None),
]
ITEMS = [
    ("Copy paper A4 (box of 5 reams)", 24.99), ("Toner cartridge HP 58A", 89.50), ("Concrete mix 40kg", 7.85),
    ("Rebar 12mm x 6m", 14.20), ("Excavator rental (day)", 420.00), ("Freight LCL Shanghai-LA", 1250.00),
    ("Customs clearance fee", 175.00), ("Pallet handling", 12.50), ("IT support (hour)", 95.00),
    ("Laptop Dell Latitude 5440", 1149.00), ("Microsoft 365 Business (user/month)", 22.00),
    ("Catering - lunch for 20", 380.00), ("Fuel surcharge", 65.00), ("Safety helmets", 18.75),
    ("Steel sheet 2mm", 210.00), ("Warehouse storage (pallet/week)", 9.00), ("Delivery charge", 45.00),
]


def money(v: float, sym: str) -> str:
    return f"{sym}{v:,.2f}"


def make_invoice(i: int, rng: random.Random) -> dict:
    v = rng.choice(VENDORS)
    inv_date = date(2026, rng.randint(1, 10), rng.randint(1, 28))
    terms = rng.choice([15, 30, 30, 45, 60])
    lines = []
    for _ in range(rng.randint(1, 6)):
        desc, price = rng.choice(ITEMS)
        qty = rng.choice([1, 1, 2, 3, 5, 10, 12])
        lines.append({"description": desc, "quantity": float(qty), "unit_price": price, "amount": round(qty * price, 2)})
    subtotal = round(sum(l["amount"] for l in lines), 2)
    tax = round(subtotal * v[4], 2)
    total = round(subtotal + tax, 2)
    broken = i % 10 == 7  # every 10th invoice has a wrong printed total
    printed_total = round(total + rng.choice([10.0, -5.0, 100.0]), 2) if broken else total
    po = f"PO-{rng.randint(1000, 9999)}" if rng.random() < 0.4 else None
    return {
        "file": None, "vendor_name": v[0], "vendor_address": v[1], "currency": v[2], "symbol": v[3],
        "vendor_tax_id": v[5], "invoice_number": rng.choice(["INV-", "", "A", "2026-"]) + str(rng.randint(1000, 99999)),
        "invoice_date": inv_date.isoformat(), "due_date": (inv_date + timedelta(days=terms)).isoformat(),
        "payment_terms": f"Net {terms}", "subtotal": subtotal, "tax": tax, "total": printed_total,
        "po_number": po, "line_items": lines, "expect_review": broken,
    }


def draw(c: canvas.Canvas, d: dict, layout: int, size) -> None:
    W, H = size
    s = d["symbol"]
    if layout == 0:  # classic
        c.setFont("Helvetica-Bold", 16); c.drawString(20 * mm, H - 25 * mm, d["vendor_name"])
        c.setFont("Helvetica", 9); c.drawString(20 * mm, H - 31 * mm, d["vendor_address"])
        if d["vendor_tax_id"]: c.drawString(20 * mm, H - 36 * mm, f"Tax ID: {d['vendor_tax_id']}")
        c.setFont("Helvetica-Bold", 22); c.drawRightString(W - 20 * mm, H - 25 * mm, "INVOICE")
        c.setFont("Helvetica", 10)
        y = H - 50 * mm
        for label, val in [("Invoice No:", d["invoice_number"]), ("Invoice Date:", d["invoice_date"]),
                           ("Due Date:", d["due_date"]), ("Terms:", d["payment_terms"])] + (
                [("PO Number:", d["po_number"])] if d["po_number"] else []):
            c.drawString(W - 80 * mm, y, label); c.drawRightString(W - 20 * mm, y, val); y -= 6 * mm
        c.drawString(20 * mm, H - 50 * mm, "Bill To: Acme Holdings, 1 Main St")
    elif layout == 1:  # banner header, dates as words
        c.setFillColor(colors.HexColor("#1f3a5f")); c.rect(0, H - 40 * mm, W, 40 * mm, fill=1, stroke=0)
        c.setFillColor(colors.white); c.setFont("Helvetica-Bold", 18)
        c.drawString(15 * mm, H - 20 * mm, d["vendor_name"].upper())
        c.setFont("Helvetica", 9); c.drawString(15 * mm, H - 27 * mm, d["vendor_address"])
        c.setFillColor(colors.black); c.setFont("Helvetica", 10)
        dt = date.fromisoformat(d["invoice_date"]); du = date.fromisoformat(d["due_date"])
        c.drawString(15 * mm, H - 52 * mm, f"Tax Invoice #{d['invoice_number']}")
        c.drawString(15 * mm, H - 58 * mm, f"Issued {dt.strftime('%B %d, %Y')}")
        c.drawString(15 * mm, H - 64 * mm, f"Payment due {du.strftime('%d %b %Y')} ({d['payment_terms']})")
        if d["po_number"]: c.drawString(15 * mm, H - 70 * mm, f"Your ref: {d['po_number']}")
    elif layout == 2:  # receipt-like narrow, compact
        c.setFont("Courier-Bold", 12); c.drawCentredString(W / 2, H - 20 * mm, d["vendor_name"])
        c.setFont("Courier", 9); c.drawCentredString(W / 2, H - 25 * mm, d["vendor_address"])
        c.drawString(20 * mm, H - 38 * mm, f"Bill #: {d['invoice_number']}")
        c.drawString(20 * mm, H - 43 * mm, f"Date: {date.fromisoformat(d['invoice_date']).strftime('%m/%d/%Y')}")
        c.drawString(20 * mm, H - 48 * mm, f"Due: {date.fromisoformat(d['due_date']).strftime('%m/%d/%Y')}")
    elif layout == 3:  # european
        c.setFont("Helvetica-Bold", 14); c.drawString(W - 90 * mm, H - 25 * mm, d["vendor_name"])
        c.setFont("Helvetica", 8); c.drawString(W - 90 * mm, H - 30 * mm, d["vendor_address"])
        if d["vendor_tax_id"]: c.drawString(W - 90 * mm, H - 34 * mm, f"VAT Reg: {d['vendor_tax_id']}")
        c.setFont("Helvetica", 10)
        c.drawString(20 * mm, H - 55 * mm, f"Invoice number {d['invoice_number']}")
        c.drawString(20 * mm, H - 61 * mm, f"Invoice date {date.fromisoformat(d['invoice_date']).strftime('%d.%m.%Y')}")
        c.drawString(20 * mm, H - 67 * mm, f"Due date {date.fromisoformat(d['due_date']).strftime('%d.%m.%Y')}")
        if d["po_number"]: c.drawString(20 * mm, H - 73 * mm, f"Purchase order {d['po_number']}")
    else:  # minimal / freelancer
        c.setFont("Times-Bold", 20); c.drawString(20 * mm, H - 25 * mm, d["vendor_name"])
        c.setFont("Times-Roman", 10)
        c.drawString(20 * mm, H - 33 * mm, f"Invoice {d['invoice_number']}  |  {d['invoice_date']}  |  {d['payment_terms']}")
        c.drawString(20 * mm, H - 39 * mm, f"Payment due by {d['due_date']}")
        if d["po_number"]: c.drawString(20 * mm, H - 45 * mm, f"P.O. {d['po_number']}")

    # table
    font = "Courier" if layout == 2 else "Helvetica"
    y = H - 90 * mm
    c.setFont(font + ("-Bold" if layout != 2 else "-Bold"), 9)
    cols = [20 * mm, 115 * mm, 140 * mm, W - 20 * mm]
    c.drawString(cols[0], y, "Description"); c.drawRightString(cols[1] + 10 * mm, y, "Qty")
    c.drawRightString(cols[2] + 15 * mm, y, "Unit Price"); c.drawRightString(cols[3], y, "Amount")
    c.line(20 * mm, y - 2 * mm, W - 20 * mm, y - 2 * mm)
    c.setFont(font, 9)
    for li in d["line_items"]:
        y -= 7 * mm
        c.drawString(cols[0], y, li["description"])
        c.drawRightString(cols[1] + 10 * mm, y, f"{li['quantity']:g}")
        c.drawRightString(cols[2] + 15 * mm, y, money(li["unit_price"], s))
        c.drawRightString(cols[3], y, money(li["amount"], s))
    y -= 12 * mm
    tax_label = {"GBP": "VAT (20%)", "EUR": "MwSt (19%)", "CAD": "HST (13%)", "PKR": "GST (17%)"}.get(d["currency"], "Sales Tax")
    for label, val in [("Subtotal", d["subtotal"]), (tax_label, d["tax"]), (f"Total Due ({d['currency']})", d["total"])]:
        c.setFont(font + ("-Bold" if label.startswith("Total") else ""), 10)
        c.drawRightString(cols[2] + 15 * mm, y, label); c.drawRightString(cols[3], y, money(val, s)); y -= 6 * mm
    c.setFont(font, 8)
    c.drawString(20 * mm, 20 * mm, f"Thank you for your business. Terms: {d['payment_terms']}.")


def to_scan(pdf_bytes: bytes, rng: random.Random) -> bytes:
    import pypdfium2 as pdfium
    from PIL import ImageFilter

    img = pdfium.PdfDocument(pdf_bytes)[0].render(scale=1.6).to_pil().convert("L")
    img = img.rotate(rng.uniform(-2.5, 2.5), expand=True, fillcolor=255).filter(ImageFilter.GaussianBlur(0.6))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=70)
    return buf.getvalue()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=30)
    ap.add_argument("--out", default="samples")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    rng = random.Random(args.seed)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    truth = []
    for i in range(args.count):
        d = make_invoice(i, rng)
        size = rng.choice([A4, LETTER])
        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=size)
        draw(c, d, i % 5, size)
        c.showPage(); c.save()
        pdf = buf.getvalue()
        if i % 6 == 5:  # every 6th one is a "phone photo"
            name = f"invoice_{i + 1:02d}_scan.jpg"
            (out / name).write_bytes(to_scan(pdf, rng))
        else:
            name = f"invoice_{i + 1:02d}.pdf"
            (out / name).write_bytes(pdf)
        d["file"] = name
        d.pop("symbol")
        truth.append(d)
    (out / "truth.json").write_text(json.dumps(truth, indent=2))
    print(f"Wrote {len(truth)} samples + truth.json to {out.resolve()}")


if __name__ == "__main__":
    main()
