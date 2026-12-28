# InvoiceFlow — Invoice & Receipt Processing

Reads invoices and receipts that arrive by email or upload (PDF or photo), extracts vendor, dates, amounts,
tax and line items with AI, checks them, routes them for review/approval and creates the bill — with the PDF
attached — in **QuickBooks Online** or **Xero**.

```
email (n8n Gmail trigger / built-in IMAP)  ─┐
upload page (drag & drop, many files)      ─┼─►  FastAPI  ─► text PDF? pdfplumber : vision model (Claude / GPT-4o)
POST /process (any system, API key)        ─┘        │
                                                     ▼
                         strict JSON schema + confidence per field
                                                     ▼
            validation · duplicate check · vendor match · category learning · PO match
                                                     ▼
        NEEDS_REVIEW ── review screen ──► approval chain by amount ──► APPROVED ──► SYNCED / FAILED
        READY ──(all checks pass, high confidence, small amount)──► auto-approved ─┘
```

## Screenshots

| Invoices queue | Review screen |
|---|---|
| ![Invoices](docs/screenshots/02-invoices-dashboard.png) | ![Review](docs/screenshots/03-review-screen.png) |
| **Comments & history** | **Spend report** |
| ![Comments](docs/screenshots/04-review-comments-history.png) | ![Reports](docs/screenshots/06-reports.png) |
| **Activity / audit log** | **Settings** |
| ![Activity](docs/screenshots/07-activity.png) | ![Settings](docs/screenshots/10-settings.png) |

More in [docs/screenshots](docs/screenshots). (Screenshots use the built-in rule-based extractor, which cannot read
photos; with an `ANTHROPIC_API_KEY` the fields are filled in from scans too.)

## What is in the box

| Area | Features |
|---|---|
| Intake | Upload page (multi-file, drag & drop, phone photos incl. HEIC/TIFF, auto-rotate), `POST /process` for n8n/any system, n8n Gmail workflow, **built-in IMAP inbox watcher** (no n8n needed), sender-domain allow-list, logo/signature images skipped |
| Extraction | pdfplumber for text PDFs (layout + tables), page rendering → vision model for scans, **Claude** (default, structured outputs + refusal fallback) or **OpenAI**, strict Pydantic schema, confidence per field, document type detection (invoice / receipt / credit note / statement / not-an-invoice), "Net 30" → due date, **per-vendor hints learned from corrections** |
| Validation | Lines = subtotal, subtotal + tax = total (±0.01), qty × price per line, tax-inclusive lines, missing fields, due before invoice date, future/old dates, currency code, negative totals, abnormal tax rate, low confidence |
| Duplicates | Same file blocked at upload (SHA-256), same vendor + invoice number flagged (normalised: `INV-0012` = `inv 12`, `ACME Inc` = `Acme Incorporated`), "possible duplicate" (same vendor/date/total, different number), admin override |
| Review | PDF/image left (zoom, rotate), editable fields right, low-confidence fields yellow, errors red, live "does it add up" check, line-item editor, expense-category picker from your ledger, approve / reject / re-extract, **Next** button to work through the queue, keyboard shortcuts, full history |
| Approvals | Auto-approve (configurable confidence + max amount), **approval chain by amount** (levels, roles, different person per level), personal approval limits, roles: viewer / reviewer / approver / admin |
| Accounting | QuickBooks Online + Xero OAuth2 (tokens encrypted at rest, auto-refresh), vendor/contact find-or-create, Bill or Vendor Credit, line accounts, tax line, rounding adjustment so the total matches exactly, PDF attached, **idempotent** (never double-posts on retry), retry button |
| Fraud checks | Warns when a bill is far above the vendor's usual amount (`anomaly_factor` x median, editable in Settings), flags first-time vendors |
| Team | Comments on every invoice (with `@@name@company.com` mentions sent to Slack), change-password, global **Activity** page (filter by action or person) |
| Reports | Spend by vendor, expense category and month, tax paid, average bill, auto-approval rate; per currency; Excel export of the period |
| Reliability | Invoices left in NEW/PROCESSING by a restart are re-processed on start-up; FAILED syncs retry automatically every 30 min (max 5 tries) or from Settings → *Retry failed syncs* |
| Pro add-ons | Vendor → expense-category learning, purchase-order matching (number or vendor+amount, over-billing check), CSV + Excel export (invoices + line items sheet), due-date payment reminders (email + Slack), vendor merge, dashboard KPIs, audit log, bulk actions, Slack alerts for review/failures |

## Quick start (local, no cloud accounts needed)

Requirements: Python 3.11+ and Node 20+.

```powershell
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env          # then put your ANTHROPIC_API_KEY in .env
uvicorn app.main:app --reload
```

```powershell
cd frontend
copy .env.local.example .env.local
npm install
npm run dev
```

Open http://localhost:3000 and sign in with `ADMIN_EMAIL` / `ADMIN_PASSWORD` from `.env`
(default `admin@example.com` / `admin123` — change it). API docs: http://localhost:8000/docs.

Without an LLM key the backend falls back to a simple rule-based extractor so you can click through the app;
it cannot read photos.

## Testing

```powershell
cd backend
pytest -q                                          # 33 tests: validation rules, full API flow, new features (no API calls)
python -m scripts.generate_samples --count 30      # 30 fake invoices in 5 layouts + 5 "phone photos" + truth.json
python -m scripts.accuracy_test --limit 10         # extraction accuracy on 10 samples
python -m scripts.accuracy_test --json             # all 30, writes accuracy_report.json
```

The accuracy script prints per-field accuracy and checks the routing rule: every 10th generated invoice has a
wrong printed total and **must** land in review. Add real invoices by dropping files in `samples/` and adding
an entry to `truth.json`.

Testing checklist from the spec:

- [ ] 95%+ field accuracy on 30 sample invoices → `python -m scripts.accuracy_test`
- [x] Totals that don't add up always go to review → `test_bad_totals_go_to_review`
- [x] The same invoice uploaded twice is blocked → `test_same_file_twice_is_blocked`, `test_same_invoice_number_different_file_is_flagged`
- [ ] The bill in QuickBooks matches exactly → connect the sandbox and run the demo below

## Deploy on Vercel

The repo deploys as **two Vercel projects** from the same GitHub repo:

| Project | Root directory | Notes |
|---|---|---|
| `invoiceflow-api` | `backend` | FastAPI as a Python function (`api/index.py`, `vercel.json`) |
| `invoiceflow-web` | `frontend` | Next.js; set `NEXT_PUBLIC_API_URL` to the API project's URL |

API environment variables (minimum):

```
SERVERLESS=true                 # process uploads inside the request, create tables at start
ENVIRONMENT=production
JWT_SECRET=<random 48+ chars>    API_KEY=<random>    ADMIN_EMAIL=...    ADMIN_PASSWORD=<strong>
CORS_ORIGINS=https://<web-project>.vercel.app
FRONTEND_URL=https://<web-project>.vercel.app
DATABASE_URL=postgresql+psycopg://...   STORAGE_BACKEND=supabase   SUPABASE_URL=...   SUPABASE_SERVICE_KEY=...
ANTHROPIC_API_KEY=...            ACCOUNTING_PROVIDER=quickbooks|xero|none
```

Without Supabase you can demo with `DATABASE_URL=sqlite:////tmp/invoiceflow.db` and
`LOCAL_STORAGE_DIR=/tmp/storage`, but **that data is wiped whenever Vercel recycles the function** — use Supabase
for anything real. Background loops (reminders, IMAP, sync retry) do not run on serverless; call
`POST /reminders/run` and `POST /sync/retry` from a Vercel Cron job or n8n, or host the API with Docker instead.

## Going to production

1. **Supabase**: create a project, run `supabase/migrations/001_init.sql` in the SQL editor (creates tables,
   locks them with RLS, creates the private `invoices` bucket). Set `DATABASE_URL` (Postgres connection
   string with `postgresql+psycopg://`), `STORAGE_BACKEND=supabase`, `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`.
2. **Secrets**: set `JWT_SECRET`, `ENCRYPTION_KEY`, `API_KEY`, `ADMIN_PASSWORD`, `ENVIRONMENT=production`.
3. **QuickBooks**: create an app at developer.intuit.com, add redirect URI
   `https://<your-api>/integrations/quickbooks/callback`, set `QBO_CLIENT_ID/SECRET`,
   `QBO_DEFAULT_EXPENSE_ACCOUNT_ID` (and `QBO_TAX_ACCOUNT_ID`), then Settings → Connect.
   Use `QBO_ENVIRONMENT=sandbox` until the demo works.
4. **Xero** (optional): create an app at developer.xero.com with redirect `https://<your-api>/integrations/xero/callback`.
5. **Email**: either import `n8n/gmail_invoice_workflow.json` into n8n (set `INVOICEFLOW_URL` and
   `INVOICEFLOW_API_KEY` env vars, attach Gmail credentials), or set `IMAP_ENABLED=true` with a Gmail app password.
6. `docker compose up --build` runs backend + frontend (`--profile n8n` adds n8n).

## Demo script (for clients)

1. Settings → connect QuickBooks sandbox.
2. Forward 5 invoices to the inbox (or drag them onto Upload).
3. Clean ones are auto-approved and appear in QuickBooks with the PDF attached; one with a wrong total
   waits in **To review** with the problem highlighted.
4. Fix it on the review screen → Approve → it shows up in QuickBooks as well.
5. Export the month to Excel.

## API overview

| Method | Path | Notes |
|---|---|---|
| POST | `/process` | multipart `file` (+ `source`, `sender`, `subject`, `sync`) → extracted invoice. `X-API-Key` header. |
| POST | `/invoices/upload` | many files, processed in background |
| GET | `/invoices` | filters: `status`, `q`, `date_from`, `date_to`, `due=soon\|overdue`, `source`, paging |
| GET | `/invoices/stats` · `/invoices/export?format=csv\|xlsx` | dashboard numbers, exports |
| GET/PATCH | `/invoices/{id}` | detail / reviewer corrections (re-validates) |
| POST | `/invoices/{id}/approve\|reject\|sync\|reprocess\|mark-paid` | workflow actions |
| POST | `/invoices/bulk` | approve / reject / sync / reprocess / mark_paid / delete many |
| GET/PATCH | `/vendors`, `/vendors/{id}`, `POST /vendors/{id}/merge/{other}` | vendor learning |
| CRUD | `/purchase-orders`, `/approval-rules`, `/users`, `/settings` | |
| GET | `/integrations`, `/integrations/{provider}/connect`, `/integrations/accounts` | ledger connection + categories |

## Project layout

```
backend/app
  main.py              FastAPI app, background loops (reminders, IMAP)
  config.py            all settings (.env)
  db.py                SQLAlchemy models, status flow, runtime settings, audit log
  schemas.py           strict LLM extraction schema + API models
  pipeline.py          ingest → extract → validate → route → auto-approve → sync
  validation.py        all validation rules + duplicate detection
  extraction/          document prep (pdfplumber / page images), Claude, OpenAI, mock
  integrations/        QuickBooks, Xero, OAuth token store, sync
  services/            vendors (learning), PO matching, approvals, reminders, IMAP, notifications
  routers/             invoices (+comments), admin (auth/users/rules/settings/vendors/POs), integrations, reports
  services/anomaly.py  amount-anomaly and new-vendor checks
backend/scripts        generate_samples.py, accuracy_test.py
backend/tests          pytest suite
frontend/              Next.js 15 + Tailwind review app
supabase/migrations    SQL schema
n8n/                   Gmail trigger workflow
```

## Pricing reminder

$800–2,000 setup + $150–500/month, or $0.20–0.50 per invoice. The per-invoice LLM cost with Claude on a
one-page invoice is a few cents; `ANTHROPIC_EFFORT=low` lowers it further for clean, text-based PDFs.
