# Zamp AP Sentinel

**Autonomous accounts-payable invoice processing: PDF in, reasoned decision out, every stage visible.**

AP Sentinel reads a vendor invoice (clean PDF or scan), matches it to a purchase order, checks the money
to the cent, screens for duplicates and fraud signals, and returns **APPROVED**, **NEEDS_REVIEW** or
**REJECTED** with a plain-English explanation and, when needed, a ready-to-send vendor email. AP managers
resolve exceptions in the UI and can teach the system a rule ("accept freight up to ₹6,000 from this vendor")
that it applies to every future invoice.

> Built for the Zamp AI Solutions Analyst case study, PS-1 (Finance / AP).

---

## Architecture: hybrid AI + deterministic core

The guiding rule: **the model reads and writes; Python decides and does the math.** Gemini never computes
a total, a tolerance or a PO balance, and nothing it returns is trusted without being re-checked.

```
                     ┌────────────────────────────── Next.js UI (Vercel) ───────────────────────────────┐
                     │  Run Invoice (upload / samples, live stepper)  ·  Dashboard  ·  Ledger  ·  Policies │
                     └──────────────┬───────────────────────────────▲─────────────────────────────────────┘
                        REST (JSON) │                               │ SSE: one event per stage
                     ┌──────────────▼───────────────────────────────┴─────────────────────────────────────┐
                     │                         FastAPI backend (Render)                                   │
                     │                                                                                    │
  invoice.pdf ──►    │  1 INGEST ──► 2 EXTRACT ──► 3 MATH_AUDIT ──► 4 VENDOR_DEDUP ──► 5 PO_MATCH ──► 6 DECISION
                     │  PyMuPDF      │ Gemini        Decimal          vendor master     explicit PO     verdict rules
                     │  SHA-256      │ structured    line × qty       fuzzy/alias       or ┆Gemini┆      atomic PO
                     │  text / OCR   │ JSON +        Σ lines=subtotal exact dup        implicit match  drawdown
                     │  routing      │ confidence    +tax+freight     near-dup fraud    split-PO cap    ┆Gemini┆ summary
                     │               │               = total          bank change       tolerance       + vendor email
                     │               ▼                                                  learned policy
                     │   ╔═════════════ AI BOUNDARY ═══════════════╗
                     │   ║ Gemini: read documents, pick a PO among ║   Everything outside the box is deterministic
                     │   ║ candidates, write prose, parse a policy ║   Python using decimal.Decimal: same input,
                     │   ║ note into a whitelisted JSON schema.    ║   same decision, every time.
                     │   ║ Output = strings, validated by Pydantic ║
                     │   ╚═════════════════════════════════════════╝
                     │                                                                                    │
                     │  SQLite: Vendors · PurchaseOrders · InvoiceRuns · RunStageEvents · PolicyFeedbackRules │
                     └────────────────────────────────────────────────────────────────────────────────────┘
```

| Stage | What happens | AI? |
|---|---|---|
| 1 Ingest | Size/type check, SHA-256, text layer extraction; under 100 chars → render pages at 200 DPI for vision OCR | No |
| 2 Extract | Header, line items, totals and per-field confidence as structured JSON (money as strings) | Gemini |
| 3 Math audit | qty × unit = line, Σ lines = subtotal, subtotal + tax + freight = total, cent-exact deltas | No |
| 4 Vendor & dedup | Tax ID / alias / fuzzy vendor match, suspended check, remit-account change, exact and near-duplicate detection | No |
| 5 PO match | Explicit PO, or Gemini picks among the vendor's open POs (result verified); split-PO ceiling; price/freight tolerance; learned policies | Only when no PO # |
| 6 Decision | Verdict from rules, atomic PO drawdown on approval, 3-sentence manager summary and vendor email | Prose only |

**Decision rule.** Any blocking violation → REJECTED. Any review-level violation → NEEDS_REVIEW. Otherwise
APPROVED. Learned policies can relax review-level checks, never blocking ones. Full detail:
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## What a reviewer can do

| Feature | Where |
|---|---|
| Line-by-line invoice vs PO table: quantity, price, freight and budget differences highlighted | Run Invoice, any matched run |
| Teach a rule, **Save rule**, then **Re-run Invoice with New Policy** on the same stored PDF | Review panel |
| Drop up to 5 files at once; they run one after another with a queue bar and summary | Run Invoice |
| **+ Add Vendor** and **+ Create PO**, then download a matching test invoice for that PO | Procurement Ledger |
| **Export Approved for ERP (CSV)**: `vendor_id, vendor_name, invoice_number, po_number, currency, approved_amount, approved_at, run_id` | AP Dashboard |

A re-run replaces the original run: the old one stays in the audit history but no longer counts in metrics,
exports or duplicate checks, and can no longer be approved.

---

## Assumptions

The case study FAQ asks candidates to *"treat ambiguity as part of the exercise: make an assumption, note
it, and move on"*, and to *"create your own test inputs … a few realistic invoice PDFs and a PO dataset."*
These are the assumptions the logic is built on.

| # | Area | Assumption | Where it shows up |
|---|---|---|---|
| 1 | Input | One invoice per PDF, up to 10 MB; text-based or scanned. Invoices arrive by email, so a forwarded `.eml` is accepted and every attached PDF becomes its own run | Stage 1 rejects non-PDF (415), oversize (413), corrupt files; `engine/email_intake.py` |
| 2 | Data | The seeded vendor master and PO table stand in for the ERP/spreadsheet and are the system of record | `backend/app/seed.py`, Procurement Ledger view |
| 3 | Money | All arithmetic is exact `Decimal` to the cent; any non-zero delta is reported, not rounded away | Stage 3, `money.py` |
| 4 | Tolerance | Default per vendor is the smaller of 2% and ₹8,000 of the PO-priced amount; vendors can carry their own | Stage 5, vendor table |
| 5 | Tax & freight | POs are issued net of GST. Tax may be added on top or embedded in prices ("GST included"); either way the math reconciles the printed totals and only the net amount consumes the PO. A tax rate above 40% is flagged. Freight is not on POs, so it counts as variance unless a learned policy allows it | Stages 3 and 5 |
| 5b | Bundled lines | A vendor may collapse an itemised PO into one summary line. That is accepted only if the bundled value equals the PO (or its open balance) within tolerance; otherwise the line is unmatched and goes to review | Stage 5 `check_variance` |
| 6 | Split billing | Vendors may bill a PO in parts; cumulative invoiced may not exceed PO total + tolerance | Stage 5 drawdown, Ledger bars |
| 7 | Exact duplicates | Same file hash, or same vendor + same invoice number after normalisation (`INV 8841` = `INV-8841`), is rejected | Stage 4 tier 1 |
| 8 | Near duplicates | Same vendor + identical total + dated within 14 days + >85% line overlap is held for review, not rejected (could be legitimate recurring billing) | Stage 4 tier 2 |
| 9 | Vendors | Unknown or suspended vendors cannot be paid → rejected. A changed remit-to account is a fraud signal → review | Stage 4 |
| 10 | PO required | Auto-approval requires a matched PO; no PO (explicit or inferred) → review | Stages 5–6 |
| 11 | Closed/expired POs | Closed PO → reject; expired but open → review | Stage 5 |
| 12 | Scope | APPROVED means "ready to pay" and draws down the PO; payment execution and ERP posting are out of scope | Stage 6 |
| 13 | Human control | Reviewers can resolve NEEDS_REVIEW, or override an automatic rejection once; every action is audited | `/resolve`, HUMAN_REVIEW event |
| 14 | AI cost | Runs on the Gemini free tier; costs are shown as a paid-equivalent estimate (₹26.40 / ₹220.00 per 1M tokens, assuming ₹88 per US dollar of list price) | Decision card, Dashboard |
| 15 | Demo persistence | SQLite; on Render's free tier the disk is ephemeral, so the demo re-seeds itself after a restart | `render.yaml` |

---

## Edge-case matrix

All inputs are generated PDFs in [`test_invoices/`](test_invoices/) and run through the same pipeline as a
manual upload (one click each under *Quick Demo Samples*). Run them in order after **Reset Demo State** (10 only auto-approves after the 08 rule is taught). The 5-minute presentation order is in [`docs/DEMO_SCRIPT_5MIN.md`](docs/DEMO_SCRIPT_5MIN.md); interview prep is in [`docs/INTERVIEW_QA_PREP.md`](docs/INTERVIEW_QA_PREP.md).

| # | Sample | Expected | What it proves |
|---|---|---|---|
| 01 | Happy Path: Apex, PO-2026-1001 | **APPROVED** | Exact 3-way match; PO drawn down to CLOSED atomically |
| 02 | Near-Duplicate Fraud: BlueRiver INV-8814 | **NEEDS_REVIEW** | Catches a re-bill of historical INV-8841 under a transposed number: same total, 7 days apart, 100% line overlap |
| 03 | Split-PO, 2nd half: BlueRiver INV-8902 | **APPROVED** | Cumulative billing check: PO-2026-1002 goes 50% → 100% |
| 04 | Implicit PO: Cobalt, no PO number | **APPROVED** | Gemini infers PO-2026-1003 over a decoy PO from the same vendor; choice verified against the candidate list |
| 05 | Closed PO: Northfield | **REJECTED** | Billing against a closed, expired PO |
| 06 | Suspended Vendor: Meridian | **REJECTED** | Valid PO but vendor suspended; remit account also changed |
| 07 | Corrupt Math: Cobalt | **NEEDS_REVIEW** | Total overstated by exactly ₹4,000.00; vendor email cites the figures |
| 08 | Freight Variance: Cobalt | **NEEDS_REVIEW** | ₹4,800 freight vs ₹2,880 tolerance. HITL demo: approve + teach "accept freight up to ₹6,000" → next similar invoice auto-approves |
| 09 | Scanned (Vision OCR): Cobalt, ₹72,000 on PO-2026-1005 | **APPROVED** with Gemini · NEEDS_REVIEW offline | Image-only PDF routed to vision extraction |
| 10 | Freight Follow-up: Cobalt, no PO number, ₹4,800 freight | **APPROVED** after the 08 rule · NEEDS_REVIEW before | Learned policy: a fresh invoice (not a re-upload, which would be an exact duplicate) passes under the taught ₹6,000 freight limit |
| 11 | Bundled + GST: Northfield, PO-2026-1007 | **APPROVED** | One summary line for an itemised PO plus 18% GST on top: the bundle is matched to the PO value and only the ₹5,28,000.00 net amount draws the PO |
| 12 | GST-Inclusive: Apex, PO-2026-1008 | **APPROVED** | Tax embedded in prices ("GST included"): totals reconcile without counting tax twice; goods compared to the PO net of GST |
| 13 | Email: No Invoice # / Date (Cobalt, `.eml`) | **NEEDS_REVIEW** | Arrives as a vendor email; the attached PDF has no invoice number or date, so both are named and a reissue request is drafted |
| — | Any file uploaded twice | **REJECTED** | Exact duplicate by SHA-256 |

---

## Run locally

**Prerequisites:** Python 3.13, Node 22. A Gemini API key is optional: without one the engine runs in a
deterministic offline mode (regex extraction, templated text) so the full demo still works.

```bash
cp .env.example .env              # optionally add GEMINI_API_KEY (https://aistudio.google.com/apikey)

# Backend  →  http://localhost:8000
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000

# Frontend →  http://localhost:3000   (new terminal)
cd frontend
npm install
npm run dev
```

On Windows PowerShell, create and use the backend environment like this instead:

```powershell
cd backend
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

**One command with Docker:** `docker compose up --build`, then open http://localhost:3000.

**Checks:** `cd backend && pytest -q` (126 tests) · `cd frontend && npm run build`.

---

## Deploy: Render (API) + Vercel (UI)

Deploy the backend first, because the frontend bakes the API URL in at build time. Once both services are
connected to the repository, `git push origin main` redeploys them.

A Render service created by hand as **Docker** with root directory `backend` also works: its Dockerfile
generates the demo samples during the build.

**1. Backend on Render**
1. Push the repo to GitHub.
2. Render → **New → Blueprint** → select the repo. Render reads [`render.yaml`](render.yaml) and creates
   `ap-sentinel-api` (Python, free plan, health check `/api/ping`).
3. When prompted, set:
   - `GEMINI_API_KEY`: your key (leave empty for offline mode)
   - `CORS_ORIGINS`: `http://localhost:3000` for now (the Vercel URL is added in step 3)
4. Wait for the deploy, then open `https://<service>.onrender.com/api/health` and confirm `"status": "ok"`.
   If the build reports an unavailable Python version, set `PYTHON_VERSION` to any available 3.13.x.

**2. Frontend on Vercel**
1. Vercel → **Add New → Project** → import the repo.
2. Set **Root Directory** to `frontend` (framework auto-detects as Next.js; [`frontend/vercel.json`](frontend/vercel.json) pins the commands).
3. Add the environment variable `NEXT_PUBLIC_API_URL=https://<service>.onrender.com`, then deploy.

**3. Connect them**
1. In Render, set `CORS_ORIGINS=https://<project>.vercel.app,http://localhost:3000`
   (optional, for preview URLs: `CORS_ORIGIN_REGEX=https://<project>(-[a-z0-9-]+)?\.vercel\.app`). Render redeploys.
2. Open the Vercel URL, click **Happy Path**, and confirm the stepper streams to APPROVED.
3. If you change `NEXT_PUBLIC_API_URL` later, redeploy the frontend: the value is compiled into the build.

**Before a live interview:** open the app 2–3 minutes early. Free Render instances sleep after ~15 minutes
idle; the UI shows a "Waking up the backend…" banner and retries automatically, but warming it first keeps the
demo smooth. Click **Reset Demo State** before the first run.

---

## Reliability notes

| Risk | Mitigation |
|---|---|
| Render cold start (30–60 s) | `/api/ping` warm-up on page load; GETs retry with backoff for up to 90 s behind a status banner; uploads and approvals wait for the API to be awake and are never retried blindly (no duplicate runs) |
| SSE dropped by a proxy | `X-Accel-Buffering: no` + keep-alive pings; the UI falls back to polling the run automatically |
| Concurrent writes on SQLite | WAL journal + 15 s `busy_timeout`; PO drawdown is compare-and-swap, so concurrent approvals cannot overdraw a PO |
| Gemini rate limits (free tier) | Exponential backoff with jitter on 429/5xx (5 attempts), 60 s request timeout; a live "Waiting on Gemini… retrying in N s" banner during back-off; other 4xx fail fast to review |
| Bad model output | Pydantic schema validation; money parsed to `Decimal`; implicit PO choice must be in the candidate list |
| Missing API key | Offline engine keeps the whole demo working at zero cost |
| Bad uploads | 415 for non-PDF, 413 over 10 MB, 422 for an empty, corrupt or password-protected PDF (checked before a run is created); the UI checks size and type first |
| Unexpected server error | JSON `{"detail": ...}` 500s (never a traceback), with CORS headers so the UI can show the message |
| Crash mid-run / restart | A crash outside a stage still ends the run as NEEDS_REVIEW; on startup any run left PROCESSING is moved to NEEDS_REVIEW |
| Double clicks / overlapping runs | One app-wide lock holds upload and samples while any run is processing, across page changes; previous SSE streams and polling timers are closed and stale events ignored; earlier results stay under *Recent runs* |
| Two approvals or re-runs at once | The run is claimed with a compare-and-swap first, so the second request gets 409 and the PO is drawn once |
| Slow model call during a write | Rules are parsed and summaries written before any database write, so no write lock waits on Gemini |
| Reset during a run | In-flight runs are cancelled before the database is reset |
| Ephemeral disk on Render free | Auto re-seed on startup; attach a Render Disk to persist (see comments in `render.yaml`) |

---

## Repository

```
backend/        FastAPI · async SQLAlchemy (SQLite) · Pydantic v2 · google-genai · PyMuPDF
  app/engine/   the 6 stages, LLM gateway, Decimal math, SSE bus, policy memory
  tests/        126 pytest tests (math, split-PO, duplicates, pipeline, API, Gemini client, robustness)
frontend/       Next.js 16 App Router · TypeScript · Tailwind v4 · Lucide
test_invoices/  12 demo PDFs + 1 vendor email (.eml) + manifest (regenerate: cd backend && python -m scripts.generate_test_invoices)
docs/           ARCHITECTURE.md (API, rules, cost model) · screenshots/
render.yaml     Render Blueprint (backend)
docker-compose.yml  one-command local stack
```
