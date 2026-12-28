"""Run extraction on sample invoices and print field accuracy.

    python -m scripts.accuracy_test --limit 10            # first 10 samples
    python -m scripts.accuracy_test --dir samples --json   # all, plus a JSON report

Compares against samples/truth.json (from scripts/generate_samples.py, or hand-written for real invoices).
Also checks the routing rule: invoices whose totals do not add up must go to review.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rapidfuzz import fuzz  # noqa: E402

from app.extraction import document  # noqa: E402
from app.pipeline import _extractor  # noqa: E402
from app.validation import check_amounts, check_fields, normalize_invoice_number, normalize_vendor  # noqa: E402

FIELDS = ["vendor_name", "invoice_number", "invoice_date", "due_date", "currency", "subtotal", "tax", "total",
          "po_number", "line_items"]


def same(field: str, got, want) -> bool:
    if field == "vendor_name":
        return fuzz.token_set_ratio(normalize_vendor(got), normalize_vendor(want)) >= 90
    if field == "invoice_number":
        return normalize_invoice_number(got) == normalize_invoice_number(want)
    if field in ("subtotal", "tax", "total"):
        if want is None:
            return got in (None, 0, 0.0)
        return got is not None and abs(float(got) - float(want)) <= 0.01
    if field == "po_number":
        norm = lambda s: "".join(ch for ch in (s or "").upper() if ch.isalnum())  # noqa: E731
        return norm(got) == norm(want)
    if field == "line_items":
        if len(got) != len(want):
            return False
        return all(abs(g["amount"] - w["amount"]) <= 0.01 for g, w in zip(got, want))
    if field == "currency":
        return (got or "").upper() == (want or "").upper()
    return (got or None) == (want or None)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="samples")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--json", action="store_true", help="write accuracy_report.json")
    args = ap.parse_args()

    root = Path(args.dir)
    truth = json.loads((root / "truth.json").read_text())
    if args.limit:
        truth = truth[: args.limit]
    provider, extract = _extractor()
    print(f"Provider: {provider} | samples: {len(truth)}\n")

    per_field = {f: [0, 0] for f in FIELDS}
    routing_ok = 0
    report = []
    started = time.time()
    for t in truth:
        data = (root / t["file"]).read_bytes()
        mime = document.sniff_mime(data, None, t["file"])
        t0 = time.time()
        try:
            prepared = document.prepare(data, mime)
            res = extract(prepared, None).model_dump()
        except Exception as exc:  # count as all-wrong
            print(f"  {t['file']:<26} ERROR {exc}")
            for f in FIELDS:
                per_field[f][1] += 1
            report.append({"file": t["file"], "error": str(exc)})
            continue
        wrong = []
        for f in FIELDS:
            ok = same(f, res.get(f), t.get(f))
            per_field[f][0] += ok
            per_field[f][1] += 1
            if not ok:
                wrong.append(f"{f}: got {res.get(f) if f != 'line_items' else len(res.get(f) or [])}"
                             f" want {t.get(f) if f != 'line_items' else len(t.get(f) or [])}")
        issues = check_amounts(res["subtotal"], res["tax"], res["total"], res["line_items"], 0.01)
        # same field rules as the pipeline (missing vendor/number/date/total also force review)
        from datetime import date as _d
        from types import SimpleNamespace

        def _dt(v):
            try:
                return _d.fromisoformat(v[:10]) if v else None
            except ValueError:
                return None
        issues += check_fields(SimpleNamespace(
            document_type=res.get("document_type"), vendor_name=res.get("vendor_name"),
            invoice_number=res.get("invoice_number"), invoice_date=_dt(res.get("invoice_date")),
            due_date=_dt(res.get("due_date")), total=res.get("total"), currency=res.get("currency")))
        to_review = any(i["severity"] == "error" for i in issues)
        routed_ok = (to_review == t["expect_review"]) or (to_review and not t["expect_review"])
        must_review_missed = t["expect_review"] and not to_review
        routing_ok += not must_review_missed
        score = (len(FIELDS) - len(wrong)) / len(FIELDS)
        flag = "MISSED-REVIEW" if must_review_missed else ("review" if to_review else "ok")
        print(f"  {t['file']:<26} {prepared.method:<6} {score:6.0%}  {time.time() - t0:5.1f}s  {flag}")
        for w in wrong:
            print(f"      - {w}")
        report.append({"file": t["file"], "method": prepared.method, "score": score, "wrong": wrong,
                       "to_review": to_review, "expect_review": t["expect_review"], "routed_ok": routed_ok})

    print("\nField accuracy")
    total_ok = total_n = 0
    for f, (ok, n) in per_field.items():
        total_ok += ok
        total_n += n
        print(f"  {f:<16} {ok:>3}/{n:<3} {ok / n if n else 0:6.1%}")
    overall = total_ok / total_n if total_n else 0
    print(f"\nOVERALL FIELD ACCURACY: {overall:.1%}   (target 95%+)")
    print(f"Broken totals sent to review: {routing_ok}/{len(truth)} invoices routed safely")
    print(f"Time: {time.time() - started:.1f}s")
    if args.json:
        Path("accuracy_report.json").write_text(json.dumps(
            {"provider": provider, "overall": overall,
             "per_field": {f: ok / n if n else 0 for f, (ok, n) in per_field.items()}, "files": report}, indent=2))
        print("Wrote accuracy_report.json")
    sys.exit(0 if overall >= 0.95 else 1)


if __name__ == "__main__":
    main()
