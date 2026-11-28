# Zamp AP Sentinel: architecture notes

## Money
All currency is `decimal.Decimal`, quantised to 2dp with ROUND_HALF_UP (`app/money.py`).
Columns use a `Money` type that is a true `NUMERIC(12, 2)` on Postgres. SQLite has no exact
decimal storage (NUMERIC affinity can coerce to REAL), so on SQLite the same column persists the
canonical string and converts back to `Decimal` on read. JSON columns serialise Decimals as strings,
and the API returns money as JSON strings (`"848000.00"`), never floats. LLMs extract numbers;
Python does all arithmetic.

## Data model
`Vendor`, `PurchaseOrder`, `InvoiceRun`, `RunStageEvent`, `PolicyFeedbackRule` (`app/models.py`).
Enums are stored as validated strings.

## Models (Google Gemini, free tier)
Called through the official `google-genai` SDK; `GEMINI_API_KEY` is read from the environment only.
- `gemini-3.5-flash-lite` (default, `GEMINI_EXTRACTION_MODEL`; switch to `gemini-3.8-flash` for harder
  documents): multimodal extraction (text-native or vision OCR) and implicit PO matching
- `gemini-3.5-flash-lite` (`GEMINI_TRIAGE_MODEL`): AP manager summaries, vendor emails, policy rule parsing

## API (foundation)
| Method | Path | Purpose |
|---|---|---|
| GET | /api/health | DB status, table counts, configured models, billing tier |
| GET | /api/ping | no-DB liveness probe (Render health check, UI cold-start warm-up) |
| GET | /api/vendors?status= | vendor master |
| GET | /api/pos?status=&vendor_id= | POs with vendor ref and computed remaining_amount |
| GET | /api/pos/{po_number} | single PO |
| POST | /api/reset-demo | wipe and re-seed canonical demo data |

## Invoice processing engine (`backend/app/engine/`)

Each upload creates an `InvoiceRun` (PROCESSING) and starts an asyncio task. Every stage writes a
`RunStageEvent` (RUNNING, then PASSED/WARNING/FAILED) and publishes SSE events.

| # | Stage | File | LLM | What it does |
|---|---|---|---|---|
| 1 | INGEST | `ingest.py` | none | <10 MB + `%PDF-` check, SHA-256, PyMuPDF layout text. <100 chars -> 200-DPI PNGs, `VISION_OCR`; else `TEXT_NATIVE` |
| 2 | EXTRACT | `extractor.py` | Gemini extraction model | Structured JSON output (Pydantic `InvoiceExtraction`) of header, lines, totals + per-field confidence. Money returned as strings |
| 3 | MATH_AUDIT | `validator.py` | none | Mandatory fields; qty x unit = line; sum(lines) = subtotal; subtotal + tax + freight = total. Cent-exact deltas |
| 4 | VENDOR_DEDUP | `dedup.py` | none | Tax ID / exact / alias / fuzzy (>=0.85) vendor match; SUSPENDED or unknown blocks. Tier 1: same hash or same vendor + normalised invoice no. Tier 2: same vendor + identical total + dates within 14 days + >85% line overlap |
| 5 | PO_MATCH | `matcher.py`, `policy.py` | Gemini extraction model (only when no PO number) | Explicit PO or semantic match among the vendor's open POs (verified against the candidate list). Learned policy overlay. Split-PO ceiling and price/freight variance |
| 6 | DECISION | `decision.py`, `drawdown.py` | Gemini triage model | Deterministic verdict, atomic compare-and-swap PO drawdown on APPROVED, 3-sentence manager summary + vendor email |

**Decision rule.** Any BLOCK violation -> REJECTED (unknown/suspended vendor, exact duplicate, closed PO,
invalid file). Any REVIEW violation -> NEEDS_REVIEW (math mismatch, missing fields, near-duplicate, bank
change, PO overdrawn, price/freight variance, unmatched line, expired PO, low confidence). Otherwise APPROVED.
Learned policies can waive only REVIEW-level codes, never BLOCK ones.

**Over-quantity.** Billing more units on a line than the PO ordered raises `QTY_OVERBILLED` (review), because
pricing the billed quantity at the PO rate would otherwise hide it. Quantities are checked per invoice; the
split-PO ceiling limits the cumulative value.

**Reconciliation.** `engine/reconcile.py` turns the same figures the decision used into the per-line table
returned as `reconciliation` on a run.

**Tolerance.** `min(pct% of base, abs cap)`; defaults 2% / ₹8,000 from the vendor record, overridable by
learned rules (global first, then vendor-specific). Split-PO: `invoiced_to_date + grand_total <= total + tolerance`.
Variance: (invoiced goods - PO-priced goods) + (freight beyond the learned freight allowance).

**Gemini calls** (`engine/llm.py`, `GeminiLLM`). `client.aio.models.generate_content` with
`GenerateContentConfig(system_instruction=..., response_mime_type="application/json",
response_schema=<Pydantic model>)` for every call (extraction, PO match, narrative, policy parsing); the
result is re-validated against the same Pydantic model (`engine/schemas_llm.py`). Scanned pages are sent as
`Part.from_bytes(..., mime_type="image/png")`. No sampling overrides. Own exponential backoff with jitter
on 429 / 408 / 5xx / transport errors (5 attempts; free-tier rate limits are common), other 4xx fail fast.
Blocked prompts and SAFETY finishes raise a refusal that routes the run to review.

**Cost metadata ("Free Tier").** All business amounts are in rupees (INR). Actual spend on the free tier is ₹0. Tokens are still metered per call
(`prompt_token_count` in; `candidates_token_count + thoughts_token_count` out) and priced in Decimal at a
flat paid-equivalent estimate of ₹26.40 per 1M input and ₹220.00 per 1M output tokens (list price at an assumed ₹88 per US dollar). That estimate is what
`total_cost_inr` holds. `/api/health`, run summaries, SSE events and `/api/metrics` carry
`billing_tier: "Free Tier"`; metrics report `actual_llm_spend_inr` (0.00) next to
`estimated_paid_equivalent_inr`.

**Offline mode.** Without `GEMINI_API_KEY` (or `LLM_MODE=offline`) an `OfflineLLM` stands in: a regex
parser for the demo invoice layout, SKU-overlap PO matching and templated text, zero cost. It cannot read
scans, so the VISION_OCR invoice goes to review offline. Tests always use it.

## API (engine)
| Method | Path | Purpose |
|---|---|---|
| POST | /api/invoices/upload | multipart `file`; returns `run_id` (202) and starts the run |
| GET | /api/invoices/{id}/stream | SSE: `run_started`, `stage` (RUNNING/final), `complete`. Replays from DB for finished runs |
| GET | /api/invoices?status= | run history |
| GET | /api/invoices/{id} | full run incl. stages, violations, math audit, email |
| GET | /api/invoices/{id}/pdf | original PDF (inline) |
| POST | /api/invoices/{id}/resolve | `{action: APPROVE/REJECT, reviewer, note, policy_rule, policy_scope: VENDOR/GLOBAL}` |
| POST | /api/invoices/{id}/policy | save a learned rule from a run awaiting review, without deciding it |
| POST | /api/invoices/{id}/rerun | run the stored PDF again; the old run is marked `superseded_by` |
| POST | /api/vendors | add a vendor (unique name, aliases and tax ID) |
| POST | /api/purchase-orders | create a PO; line and PO totals are computed server-side in Decimal |
| GET | /api/purchase-orders/{po}/sample-invoice | a PDF invoice that bills that PO exactly, for live testing |
| GET | /api/exports/erp.csv | approved, non-superseded invoices; text cells are protected against formulas |
| GET | /api/policies | active learned rules (`?include_inactive=true`) |
| DELETE | /api/policies/{id} | deactivate (soft delete) |
| GET | /api/metrics | amount protected, auto-approval rate, avg latency, hours saved, LLM spend |
| GET | /api/samples | demo PDFs in `/test_invoices` with label, highlight tag and expected outcome |
| POST | /api/samples/{name}/run | runs a demo PDF through the exact upload path (`_start_run`); name is whitelisted |

`/resolve` accepts NEEDS_REVIEW runs and automatically REJECTED runs (once); approving an auto-rejection is
recorded as `overrode_auto_rejection` in the HUMAN_REVIEW stage event.

## Frontend (`frontend/`)
Next.js 16 App Router, TypeScript, Tailwind v4, Lucide. All views are client components talking to
`NEXT_PUBLIC_API_URL` (default `http://localhost:8000`). Money is kept as the API's exact strings and
formatted without float conversion (`lib/format.ts`); floats are used only for progress-bar widths.
- `lib/runner.ts`: the single place a run is started; holds the app-wide lock and the batch queue.
- `lib/useRunStream.ts`: `EventSource` on `/api/invoices/{id}/stream`; on error it closes the stream and
  polls `/api/invoices/{id}` every second until the run is final.
- Run Invoice (`app/page.tsx`): `?run=<id>` deep links, so dashboard "Inspect Run" replays any past run.
- Reset Demo State: two-click confirm, then `POST /api/reset-demo` and a window event every view listens to.

## Deployment and reliability
- CORS: `CORS_ORIGINS` (comma-separated exact origins, trailing slashes ignored, `*` allowed) plus optional
  `CORS_ORIGIN_REGEX` for Vercel preview URLs; localhost on any port is always allowed. No credentials are used.
- Uploads: `.pdf` name and PDF/octet-stream content type (415), at most `MAX_UPLOAD_MB` read into memory (413),
  `%PDF-` magic bytes and a PyMuPDF open (422 / INVALID_FILE).
- SQLite runs in WAL mode with a 15 s busy timeout; SSE responses send `X-Accel-Buffering: no`.
- Frontend `lib/api.ts`: GETs retry 502/503/504 and network errors with backoff for up to 90 s and publish a
  connection state (`waking` / `offline`) that `BackendStatusBanner` renders; mutations call `ensureAwake()`
  first and are never auto-retried.
- Configs: `render.yaml` (backend, repo-root working tree so `/test_invoices` ships), `frontend/vercel.json`,
  `docker-compose.yml` (backend + frontend, `.env` optional).
