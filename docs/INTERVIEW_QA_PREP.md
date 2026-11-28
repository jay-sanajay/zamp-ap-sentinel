# Interview Q&A Prep: Zamp AP Sentinel

These are ten follow-up questions a Forward Deployed Engineer interviewer is likely to ask. Each answer
is short enough to say out loud in about 60 seconds, and each one points at the code that backs it.
All paths are relative to `backend/app/` unless stated otherwise.

**The one-line thesis to come back to:** *the LLM reads and explains; deterministic code
decides and moves money.* Gemini is called for exactly four jobs: extraction (`extract_invoice`),
implicit PO matching (`match_po`), the narrative and vendor email (`write_narrative`), and turning a
reviewer's note into a policy (`parse_policy`). All four are in `engine/llm.py`. Every approve or
reject comes from `decide()` in `engine/decision.py`, which is three `if` statements over severity
levels.

---

## 1. "Why not just let the LLM do the math?"

**Short answer:** LLMs are good at reading invoices and unreliable at doing arithmetic on them. An AP
system has to be right to the cent every time, so we let Gemini transcribe the numbers and we
recompute everything ourselves.

- **No calculating in the prompt.** `EXTRACT_SYSTEM` in `engine/llm.py` says: *"Transcribe values
  exactly as printed. Do not calculate, infer, or fill in any number that is not printed."* If a
  total is missing, the model must return null rather than work it out.
- **Strings, not floats.** Money fields in the Pydantic schemas (`engine/schemas_llm.py`,
  `InvoiceExtraction` / `ExtractedLine`) are strings. They are parsed by `parse_money()`
  (`engine/validator.py`) into `Decimal`, and `to_money()` (`money.py`) refuses floats outright.
- **We redo every sum.** `audit_math()` (`engine/validator.py`) recomputes qty × unit for every
  line, then the subtotal, then subtotal + tax + freight = total. It flags `LINE_MATH`,
  `SUBTOTAL_MISMATCH` and `TOTAL_MISMATCH` with exact string deltas.
- **Storage is exact too.** The `Money` TypeDecorator stores NUMERIC(12,2) on Postgres and canonical
  strings on SQLite. `ExactJSONResponse` stops FastAPI turning Decimals into floats in API responses.
- **The proof.** Sample 07 overstates the total by exactly ₹4,000.00, and the system catches it to the
  cent. `tests/test_math.py` covers the edge cases.

**Follow-up you may get, "isn't that a lot of plumbing?":** Yes, and that is the point. The ~150
lines in `validator.py` are cheaper than one wrong payment.

---

## 2. "How do you stop a prompt injection hidden in a malicious vendor PDF?"

**Short answer:** We assume the PDF is hostile and build the system so that fooling the model gets
an attacker nothing. The model has no tools and no authority. Everything it outputs is checked
against our own master data before anything happens.

The layers, from outside in:

1. **No tools, no actions.** Gemini is only ever asked for JSON that fits a fixed Pydantic
   `response_schema`. `GeminiLLM._call` re-validates the response against that schema. The model
   cannot call anything, send email, or write to the database.
2. **The document is marked as data.** Invoice text is wrapped in `<invoice_text>…</invoice_text>`
   (`GeminiLLM.extract_invoice`). `EXTRACT_SYSTEM` tells the model that this content and any page
   images are untrusted and that instructions inside them must not be followed.
3. **The model doesn't decide.** "APPROVED" can only come from `decide()`, which reads the
   violation list. No field the model can output is a decision.
4. **Facts are checked against master data, not the PDF's claims.**
   - The vendor is resolved by `match_vendor()` against our vendor table, using tax ID first.
   - Unknown or SUSPENDED vendors are BLOCKed.
   - A changed remit-to bank account raises `BANK_MISMATCH`.
   - Line prices are compared with PO lines in `check_variance()`, and the PO ceiling is enforced by
     `check_drawdown()`.
5. **An implicit PO must be on our list.** `match_po` can only pick from candidates we supply.
   `matcher.run` checks the answer against that candidate set (`verified_candidate`), and anything
   else becomes `NO_PO_MATCH` and goes to review.
6. **Learned policy can't be talked into waiving fraud checks.** `clean_override()` in
   `engine/policy.py` keeps only waivers on the `WAIVABLE_RULES` whitelist. BLOCK-level checks
   (`DUPLICATE_INVOICE`, `VENDOR_SUSPENDED`, `UNKNOWN_VENDOR`, `PO_CLOSED`, `INVALID_FILE`) are not
   on it, and `apply_waivers()` only ever downgrades REVIEW findings.
7. **Emails are drafts only.** The vendor email is shown in the UI. Nothing is sent automatically.

**Honest residual risk:** An injection could still change what gets *extracted*, for example
nudging a quantity. It would then have to survive the math audit, the PO price and quantity
comparison, the PO ceiling, dedup, and vendor checks. An injected invoice that passes all of those
is billing exactly what a real PO already allows. Two more caveats: we have **not** red-teamed this
with real injection payloads against live Gemini, and the "ignore instructions" line in the prompt
is defence in depth, not the control.

---

## 3. "What happens when OCR misreads a digit?"

**Short answer:** A single misread digit almost always breaks an arithmetic identity or a PO
comparison, so the invoice drops to NEEDS_REVIEW instead of being paid wrong. We never "correct" the
number silently.

Here are the checks a misread digit has to get past:

| Misread | What catches it | Where |
|---|---|---|
| Unit price 2,880 read as 2,380 | qty × unit ≠ line total → `LINE_MATH`; price differs from PO line → `PRICE_VARIANCE` | `audit_math`, `check_variance` |
| Line total 72,000 read as 76,000 | Lines no longer sum to subtotal → `SUBTOTAL_MISMATCH` | `audit_math` |
| Grand total 76,800 read as 78,600 | subtotal + tax + freight ≠ total → `TOTAL_MISMATCH` | `audit_math` |
| Consistent misread on every figure | Total exceeds PO remaining + tolerance → `PO_OVERDRAWN`; doesn't match PO lines → variance | `check_drawdown`, `check_variance` |
| Model unsure | Per-field confidence < 0.70 on a mandatory field → `LOW_CONFIDENCE` | `engine/extractor.py` (`LOW_CONFIDENCE = 0.70`) |
| Invoice number misread | Could slip past tier-1 dedup, but tier-2 near-dup (same vendor, same total, ±14 days, >85% line overlap) still fires | `find_duplicates` in `engine/dedup.py` |

Scanned pages are routed to vision: under 100 characters of extractable text sends a 200-DPI render
to Gemini (`engine/ingest.py`, method `VISION_OCR`). The reviewer sees the original PDF beside the
extracted fields (`DocumentPane.tsx`), so they can compare them by eye.

**Honest status:** The vision OCR path is **untested against live Gemini**. Offline, sample 09 goes
to NEEDS_REVIEW because the offline parser can't read images, and that path is what the tests cover.
Gemini's self-reported confidence is also **uncalibrated**. The 0.70 threshold is a placeholder
until we measure it against a labelled set (see question 4's scaling plan).

---

## 4. "The Gemini free tier has tight rate limits. How does this get to 50,000 invoices a month?"

**Short answer:** The free tier is for the demo. The design already handles throttling, and scaling
up is mostly an infrastructure change, not a rewrite.

**What exists today:**
- `GeminiLLM._call` retries 408, 429, 5xx and transport errors with exponential backoff and jitter
  (`min(30s, 2^n)`), up to `LLM_MAX_ATTEMPTS` (default 5, in `config.py`). Other 4xx errors fail fast.
- If retries run out, the result is `LLMError`. It is handled at each stage: extraction becomes
  `EXTRACTION_FAILED` → review, matching becomes `NO_PO_MATCH` → review, and the narrative falls
  back to a template. A throttled invoice is delayed or reviewed, never lost or wrongly approved.
- Each invoice makes 2 Gemini calls (extract + narrative), or 3 if the PO is implicit. Model names
  come from env (`GEMINI_EXTRACTION_MODEL`, `GEMINI_TRIAGE_MODEL`).

**The arithmetic:** 50k a month is about 1,700 a day, or roughly 3,400–5,000 calls a day, with
month-end peaks. That is well beyond free-tier quotas, so production means a paid Gemini tier
or Vertex AI. The dashboard already shows a **paid-equivalent cost** at ₹26.40 in / ₹220.00 out
per MTok (`engine/costs.py`).

**Rough cost (an estimate, not measured):** With about 3k input and 600 output tokens per invoice,
that is roughly ₹0.21 per invoice, or about ₹10,500 a month at 50k. We have no live token counts yet,
so this must be measured in a pilot.

**What changes for scale:**
1. Replace `start_pipeline`'s in-process `asyncio.create_task` with a durable queue (Cloud Tasks,
   SQS or Celery) and workers. Concurrency is capped per model quota with a token bucket.
2. Move from SQLite to Postgres. The `Money` type already emits NUMERIC there.
3. Move the SSE event bus (`engine/events.py`, in-memory and single-process) to Redis pub/sub.
4. Make dedup indexed. Today `dedup.run` loads prior runs into memory, which is O(n). It should
   query (vendor_id, normalised invoice number) and (vendor_id, grand_total, date range) on indexes.

---

## 5. "How would this integrate with NetSuite or SAP?"

**Short answer:** The ERP becomes the source of truth for vendors, POs and invoiced-to-date. Our
local tables become a synced cache. The pipeline doesn't change, only the edges do.

| Edge | Today | With an ERP |
|---|---|---|
| Vendor master (status, tax ID, bank) | `seed.py` → `Vendor` table | Pull from NetSuite `vendor` (SuiteTalk REST) / SAP Business Partner (`API_BUSINESS_PARTNER`) on a schedule plus webhooks |
| Open POs + lines | `PurchaseOrder` table | NetSuite `purchaseOrder` / SAP `API_PURCHASEORDER_PROCESS_SRV` |
| Drawdown | `apply_po_drawdown()` compare-and-swap on our table | Re-read the PO's billed amount from the ERP immediately before posting, then post |
| Approved invoice | `InvoiceRun` row = APPROVED | Create a NetSuite `vendorBill` transformed from the PO, or an SAP supplier invoice (`API_SUPPLIERINVOICE_PROCESS_SRV`) |
| Rejected/held | NEEDS_REVIEW in our UI | Optionally create the bill on payment hold, so AP sees it in their usual tool |

**Design points for the interview:**
- **Idempotency.** Use our `file_hash` and run id as the ERP external ID, so a retried post can't
  create two bills.
- **Same safety model.** We keep the deterministic decision, and the ERP's own 3-way match becomes
  an extra check.
- **Where most FDE time goes.** Field mapping per customer, such as subsidiaries, tax codes and
  multi-currency, which `CURRENCY_MISMATCH` only flags today.

**Honest status:** None of this is built. There is no ERP connector code in the repo. The seam is
clean, because PO and vendor reads are confined to `matcher.py`, `dedup.py` and `drawdown.py`.

---

## 6. "How do you guarantee you never pay the same thing twice?"

**Short answer:** We have three independent controls: exact duplicate detection, near-duplicate
detection, and an atomic PO drawdown that cannot over-bill a PO even under races.

- **Tier 1, BLOCK.** `find_duplicates()` checks the same SHA-256 file hash, or the same vendor plus
  the same normalised invoice number. `normalize_invoice_number` strips prefixes, punctuation and
  leading zeros.
- **Tier 2, REVIEW.** Same vendor, identical total, invoice dates within ±14 days, and more than 85%
  line overlap. Sample 02 (INV-8814 versus historical INV-8841) is the demo.
- **Atomic drawdown.** `apply_po_drawdown()` (`engine/drawdown.py`) does
  `UPDATE … WHERE invoiced_amount_to_date = <old>`, retries on conflict, and raises
  `DrawdownConflict` if the ceiling would be breached. The decision, the stage row and the PO update
  commit in **one transaction** (`pipeline.py`, `commit=(name != "DECISION")`).
- **Split POs.** The ceiling is total + min(pct%, abs) of tolerance, checked against cumulative
  billing (`check_drawdown`). That is why sample 03 can take PO-1002 from 50% to 100% but not to
  101%.

**Honest caveat:** Two *identical* files uploaded at the same instant would each see the other as
an earlier duplicate, so both would be REJECTED. That is safe (no double payment) but unfriendly.
The fix is a unique index on `file_hash` for non-rejected runs.

---

## 7. "Won't the near-duplicate rule flag legitimate recurring bills, like monthly SaaS?"

**Short answer:** Mostly no, and when it does, it costs a human glance rather than a wrong rejection.

- **Monthly bills fall outside the window.** The window is ±14 days (`NEAR_DUP_WINDOW_DAYS`), so
  bills about 30 days apart don't collide.
- **Every condition must hold.** It needs the same vendor *and* an identical total *and* more than
  85% line overlap (`NEAR_DUP_LINE_OVERLAP`).
- **It's REVIEW, not BLOCK.** A false positive goes to a person with the matched prior invoice shown
  side by side. It is never rejected automatically.
- **Production tuning.** We would add the billing period or service dates to the fingerprint, and
  let per-vendor learned policy relax the window for vendors that bill weekly.

---

## 8. "Letting a reviewer's free text change policy sounds dangerous. How is it bounded?"

**Short answer:** The LLM only *translates* the note into a small typed structure. Code decides
what that structure is allowed to change.

- **A fixed schema.** `parse_policy` must return `PolicyOverride` (`engine/schemas_llm.py`): four
  numeric limits (`tolerance_pct`, `tolerance_abs`, `max_freight_abs`, `auto_approve_limit`) plus
  `waive_rules`, typed as a `Literal` of waivable codes.
- **Sanitised after parsing.** `clean_override()` parses numbers to non-negative Decimals, drops any
  rule not in `WAIVABLE_RULES`, and truncates the summary.
- **Limits beat waivers.** `POLICY_SYSTEM` tells the model to prefer numeric limits.
  "Accept freight up to ₹6,000" becomes `max_freight_abs: 6000.00`, not a blanket waiver. Freight
  above ₹6,000 is still measured against the normal tolerance, so ₹9,600 of freight (excess ₹3,600 against
  a ₹2,880 tolerance) goes back to review. `test_freight_variance_and_learned_allowance` in
  `tests/test_math.py` covers this.
- **Scoped to one vendor and reversible.** Each rule lives on that vendor in `PolicyFeedbackRule`
  and is shown on the Policies page. `DELETE /api/policies/{id}` soft-deletes it, and the run ledger
  records who resolved what (`resolved_by`, `resolution_note`).
- **Can't become a fraud bypass.** BLOCK checks are never waivable.

**Production additions:** a second approver for any rule above a rupee threshold, an expiry date on
rules, and a weekly report of invoices auto-approved *because of* a learned rule.

---

## 9. "What if Gemini is down, refuses, or returns garbage?"

**Short answer:** Every failure mode degrades to "a human reviews this". None of them leads to a
wrong approval or a run stuck forever.

| Failure | Handling | Code |
|---|---|---|
| 429 / 5xx / network | Backoff and retry up to 5 attempts | `GeminiLLM._call` |
| Other 4xx (bad key, bad model) | Fail fast with `LLMError` | `GeminiLLM._call` |
| Safety block / prohibited content | `LLMRefusal` (an `LLMError`) | `GeminiLLM._call` |
| Truncated output | `LLMError("output truncated")` | `GeminiLLM._call` |
| JSON that doesn't fit the schema | Re-validated with Pydantic → `LLMError` | `GeminiLLM._call` |
| Extraction fails | `EXTRACTION_FAILED` (REVIEW) | `engine/extractor.py` |
| Implicit match fails | `NO_PO_MATCH` (REVIEW) | `engine/matcher.py` |
| Narrative fails | Deterministic template (`engine = "template_fallback"`) | `engine/decision.py` |
| Any stage crashes | `SYSTEM_ERROR` (REVIEW); the run still finishes as NEEDS_REVIEW | `run_pipeline` in `engine/pipeline.py` |
| No key at all | `OfflineLLM` takes over and the UI labels the engine "offline" | `get_llm`, `/api/health` |

| Unexpected crash outside a stage | `run_pipeline` catches it, marks the run NEEDS_REVIEW and still sends the `complete` event | `_fail_run` in `engine/pipeline.py` |
| Gemini hangs | 60 s HTTP timeout (`LLM_TIMEOUT_S`), then the normal retry loop | `GeminiLLM.__init__` |
| 429 back-off in progress | A live `notice` SSE event; the UI shows "Waiting on Gemini… retrying in N s" | `notice_hook` in `engine/llm.py` |

**Honest caveat:** If the *server process* dies mid-run, the in-flight work is lost. On the next start,
`recover_interrupted_runs()` moves any run still PROCESSING to NEEDS_REVIEW, so nothing spins forever,
but the invoice has to be re-run. A durable queue (question 4) would resume it instead.

---

## 10. "How did you test this, and what isn't proven yet?"

**Short answer:** 84 automated tests pass and the full demo flow is verified end to end, but all of
it ran against a deterministic offline stand-in for Gemini. Here is exactly what is and isn't
proven.

**Proven (automated, `cd backend && pytest -q` → 84 passed):**
- **Tax, bundling and email intake** (`tests/test_robustness.py`): GST on top and GST embedded
  both reconcile and draw the PO net of tax, a bundled line is matched only when it equals the PO, an
  implausible tax rate is flagged, and `.eml` files with one, two or no PDFs are handled.
- **Messy and missing input never crashes** (`tests/test_robustness.py`): missing or garbage
  `invoice_number`, `grand_total`, `invoice_date` and vendor name, null or garbage line items,
  missing confidence, bundled lines with separate tax, tax-inclusive totals, a crash outside a stage,
  startup recovery, the 429 notice, JSON 500s with CORS headers, and corrupt or empty uploads.
- **Exact-decimal math and edge cases** (`tests/test_math.py`).
- **Split-PO ceilings, the compare-and-swap drawdown and both dedup tiers**
  (`tests/test_split_and_dedup.py`). The drawdown tests are sequential: no real concurrent-writer
  stress test exists yet.
- **The samples through the full pipeline** (`test_demo_suite` in `tests/test_pipeline.py`).
  `test_demo_script_order` in `tests/test_api_engine.py` replays the exact presentation order,
  including 02 after 03 → REJECTED and the learned-rule loop 08 → resolve → 10 APPROVED.
- **The Gemini client's own logic, using a fake SDK client:**
  - retry with backoff on 429,
  - no retry on 400,
  - model names from env and the Pydantic `response_schema` sent.

  The safety-block, truncation and schema-re-validation branches exist in `GeminiLLM._call` but
  have **no dedicated test**.
- **API hardening:**
  - upload validation (415, 413, 422),
  - CORS for localhost and the Vercel regex,
  - the `X-Accel-Buffering` header on SSE,
  - `/api/ping`.
- **The frontend builds** with zero TypeScript errors (`npm run build`), and the four views were
  driven in a headless browser against the local backend.

**Not proven, so say this plainly if asked:**
- **No live Gemini call has ever been made.** No API key was used during development, so prompt
  quality, extraction accuracy, token counts and real latency are all unmeasured.
- **Vision OCR (sample 09) is untested live.** Offline it deliberately goes to NEEDS_REVIEW.
- **The SSE polling fallback** (`frontend/lib/useRunStream.ts`) is written to take over when
  EventSource fails, but it has never been triggered on a real network or proxy.
- **Deployment is untested.** Docker images were never built (no daemon was available; only
  `docker compose config` was validated). `render.yaml` and `vercel.json` have not been deployed.
  The cold-start banner was tested only by stopping the local backend.
- **Not built for scale yet:**
  - in-process task runner,
  - single-process event bus,
  - in-memory dedup scan,
  - no confidence calibration.

**What I'd do in week 1 of a pilot:**
1. Run 200 of the customer's real, labelled invoices through live Gemini.
2. Measure field-level accuracy and calibrate the 0.70 threshold against it.
3. Record the real cost per invoice.
4. Only then turn on auto-approval, starting below a low `auto_approve_limit`.

---

## Bonus: "Tax can be embedded or separated. How do you handle both?"

**Short answer:** Gemini reports the tax and whether the prices already include it (`tax_inclusive`
in `InvoiceExtraction`). The code then does the rest:
- **The math audit adapts.** `audit_math` adds tax on top only when it is separate, so a GST-inclusive
  invoice isn't flagged for "missing" tax.
- **Tax never eats PO budget.** POs are assumed to be issued net of tax (an assumption on the Process
  Map), so `ctx.money["po_amount"] = total − tax` is what `check_drawdown` and `apply_po_drawdown` use.
- **Embedded tax is removed before comparing goods prices.** `check_variance(embedded_tax=…)` strips it
  first.
- **Implausible tax is flagged.** A rate above 40% (the highest GST slab) raises `TAX_RATE_UNUSUAL`.

Samples 11 (GST on top, bundled line) and 12 (GST included) show both cases live.

**Honest status:** The offline parser detects "GST included" with a regex. Whether live Gemini sets
`tax_inclusive` reliably on real vendor layouts is untested. CGST and SGST printed as separate lines are not modelled:
the schema has one tax field.
