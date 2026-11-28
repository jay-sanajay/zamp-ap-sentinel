# AP Sentinel: 5-minute demo script

**Audience:** a non-technical AP buyer and a Zamp hiring manager. **Format:** Loom, live screen only, no slides.
**Speaking pace:** about 140 words a minute. Lines under **Say** are written to be spoken.
Lines under **Do** are your exact clicks.

---

## Pre-flight (do this 5 minutes before you hit record)

1. **Wake the backend.** Open the app. If the amber "Waking up the backend…" banner shows, wait for it to clear
   (Render's free tier sleeps after ~15 minutes idle).
2. **Check the engine.** Sidebar footer should read **Engine: Gemini** and **Billing: Free Tier**.
   - If it says **Offline**, the demo still runs. The one difference is the scanned invoice in segment 3:
     offline mode can't read images, so it lands in review. Use the "offline" lines marked below.
3. **Click Reset Demo State** (click twice to confirm). This restores the seed: PO-2026-1002 at 50%, no learned rules.
4. **Two browser tabs:** Tab A = Run Invoice (`/`), Tab B = Procurement Ledger (`/ledger`). Browser zoom 90%.
5. **Rehearse once with your real key.** The live Gemini path, especially the scanned invoice, has not been run
   end to end yet (see "Honest status" in [INTERVIEW_QA_PREP.md](INTERVIEW_QA_PREP.md)). Don't let the recording be its first run.
6. Have this rule text ready to paste: `For Cobalt Cloud, accept freight up to ₹6,000 without review.`

**Run order (it matters):** Happy Path → Split-PO → Scanned → Freight Variance → teach rule → Freight Follow-up →
Near-Duplicate Fraud. This exact order is covered by `test_demo_script_order` in `backend/tests/test_api_engine.py`.

---

## 0:00–0:45 · The problem, and why hybrid beats an LLM wrapper

**Screen:** Run Invoice page, nothing loaded.

**Say:**
> "An AP team receives hundreds of vendor invoices a month as PDFs. For each one, someone finds the purchase
> order, checks the numbers, and decides whether to pay. It's slow, and on a Friday afternoon it's where
> expensive mistakes happen: duplicate payments, over-billing, paying a vendor you've suspended.
>
> The obvious fix is to hand the PDF to an AI and ask 'should we pay this?'. I didn't do that, because a
> language model can confidently add numbers wrong, and you can't audit a guess. So AP Sentinel splits the
> job. Gemini does what it's good at: reading messy documents and writing explanations. Every rupee
> decision is made by plain, deterministic code using exact decimal math, so the same invoice gets the same
> answer every time, and every step is on screen."

---

## 0:45–1:45 · Happy path: live stages and the PO ledger updating

**Do:** Click **Happy Path** in *Quick Demo Samples*.

**Say (while the stepper fills in):**
> "This is a real PDF from Apex Industrial, going through the same pipeline as a manual upload. On the
> right, six stages stream in live. Ingest fingerprints the file. Extraction is Gemini reading the invoice
> into structured fields: you can see a confidence score per field when I flip to the JSON tab."

**Do:** Click **Extracted JSON** (left pane) for two seconds, then back to **Source PDF**.
Expand stage **3 Deterministic math**.

**Say:**
> "Here's the boundary. Gemini read the numbers; it didn't add them. This stage recomputes every line,
> the subtotal and the total in exact decimals: eight lakh forty-eight thousand, delta zero point zero zero. Then
> we check the vendor is approved, find the PO, and confirm the amount fits it."

**Do:** Point at the green **APPROVED** decision card, then the **Free Tier · est. paid equiv.** badge.

**Say:**
> "Approved, with a plain-English reason an AP manager can read, the run time, and the AI cost. This runs
> on Gemini's free tier; the badge shows what it would cost on a paid plan."

**Do:** Switch to Tab B (Ledger), click **Refresh**. Point at **PO-2026-1001: 100%, CLOSED**.

**Say:**
> "And the PO balance was drawn down at the moment of approval: fully billed, so it's now closed."

---

## 1:45–3:00 · Split-PO drawdown and the scanned-invoice (vision OCR) path

**Do:** Stay on the Ledger. Point at **PO-2026-1002: 50%**.

**Say:**
> "Vendors often bill one PO in parts. BlueRiver already billed half of this freight PO last month."

**Do:** Tab A → click **Split-PO (2nd half)**. Wait for **APPROVED**. Expand **5 PO match & policy** and point
at *Remaining before → after: ₹9,60,000.00 → ₹0.00*.

**Say:**
> "Here's their second invoice. The system checks the running total, not just this invoice: already billed
> plus this one must stay within the PO plus tolerance. It fits exactly."

**Do:** Tab B → **Refresh**. Point at the bar: **PO-2026-1002 50% → 100%**.

**Say:**
> "And the bar jumps from fifty to a hundred. If they try to bill a third time, it won't fit."

**Do:** Tab A → click **Scanned (Vision OCR)**. Expand **1 Ingestion & triage**, point at *Mode: VISION_OCR*.

**Say:**
> "Not every vendor sends a clean PDF. This one is a scan, an image with no text layer at all. The first stage
> notices there's no readable text and switches route: it renders the pages as images and sends those to Gemini's
> vision model instead."

**If Engine = Gemini, say:**
> "Same checks downstream: the math, the vendor, the PO. Approved, and this Cobalt PO now shows a partial drawdown."

**If Engine = Offline, say instead:**
> "In offline mode there's no vision model, so it can't read the scan. Notice it doesn't guess: it routes the
> invoice to a person, with 'missing fields' as the reason. That's the safe default."

---

## 3:00–4:15 · Freight variance → human review → teach a rule → auto-approve

**Do:** Click **Freight Variance**. Wait for **NEEDS REVIEW**. Expand **5 PO match & policy**.

**Say:**
> "Cobalt billed four thousand eight hundred rupees of freight that isn't on the PO. Our tolerance for this amount is two thousand eight hundred
> and eighty rupees, so it stops and asks a human. It doesn't reject it, because freight disputes are normal, and it
> doesn't pay it, because nobody agreed to it."

**Do:** Scroll to the **Human-in-the-loop review** panel. Point at the drafted email, click **Copy**.

**Say:**
> "It's already drafted the email to the vendor with the exact figures, ready to send if we want to push back."

**Do:** Paste the rule into **Teach a policy rule**: `For Cobalt Cloud, accept freight up to ₹6,000 without review.`
Keep *this vendor*. Click **Approve**. Point at **Policy learned, applied to future runs** and the JSON.

**Say:**
> "But say our manager knows freight under six thousand rupees from this vendor is fine. They approve it and
> teaches that in plain English. The AI turns it into a precise rule: freight allowance six thousand rupees,
> this vendor only. Rules like this can relax a review check. They can never override a hard stop like a
> suspended vendor or a duplicate."

**Do:** Click **Freight Follow-up (after rule)**. Wait for **APPROVED**. Expand **5 PO match & policy** and point
at *PO: PO-2026-1005 · IMPLICIT_LLM* and *Learned rules applied: 1*.

**Say:**
> "Here's Cobalt's next invoice. Two things happen. It has no PO number on it at all, so the system works out
> which of Cobalt's open POs it belongs to, then verifies that choice. And it has the same kind of freight, which
> now goes straight through under the rule we just taught. That's one fewer exception every month, forever."

---

## 4:15–5:00 · Fraud catch, ROI dashboard, audit trail, what's next

**Do:** Click **Near-Duplicate Fraud**. Wait for **REJECTED**. Point at the **NEAR_DUPLICATE** and **PO_CLOSED** chips.

**Say:**
> "Last one. BlueRiver sends invoice 8814. We already paid 8841: same amount, same lines, a week apart, digits
> swapped. A tired person approves that. The system flags it as a likely re-bill, and since that PO is now fully
> billed, it's rejected outright."

**Do:** Sidebar → **AP Dashboard**. Point at **Amount Protected**, **Auto-Approval Rate**, then click **Inspect Run** on
the rejected row for two seconds, then **Audit JSON**.

**Say:**
> "The dashboard is the buyer's view: how many invoices went through untouched, how many exceptions were
> caught, and the amount protected: nine lakh sixty thousand rupees from that one catch. Every run keeps its full audit trail,
> exportable for your auditors.
>
> For a company doing fifty thousand invoices a month, next I'd build three things: two-way sync with the ERP,
> NetSuite or SAP, so vendors and POs come from the system of record and approved bills post back; email
> ingestion straight from the AP inbox (the app already accepts a forwarded email; next is reading the mailbox
> directly); and calibrating the confidence scores against real
> reviewer outcomes, so we know exactly when it's safe to auto-approve more. Thanks for watching."

---

## For the live interview (beyond the 5 minutes)

The interviewers will ask for edge cases. These three map one-to-one to lines in the PS-1 brief. Run them
after the scripted sequence; none of them depends on the others.

| Brief says | Click | Point at |
|---|---|---|
| "Line items might be itemised or bundled. Tax might be … separated" | **Bundled + GST** | Step 5: *Line items: bundled → matched to full PO*, *Drawn against PO: ₹5,28,000.00 (net of tax)*; Ledger shows PO-2026-1007 at ₹5,28,000 / ₹5,28,000 |
| "Tax might be embedded" | **GST-Inclusive** | Step 3: *Tax ₹51,840.00 (embedded, 18.00%)*; total reconciles without adding tax twice |
| "All by email … no invoice number, no date" | **Email: No Invoice # / Date** | The pink *Received by email from billing@cobaltcloud.example* badge, MISSING_FIELDS naming both fields, and the drafted reissue email |

### Live extras

1. **Teach and re-run** (use after Reset Demo State): click **Freight Variance**, read the amber *+₹4,800.00
   freight variance* in the reconciliation table, type `Allow up to ₹6,000 freight variance for this vendor`,
   click **Save rule**, then **Re-run Invoice with New Policy**. It flips to APPROVED.
2. **Prove it is live:** Ledger → **+ Add Vendor** → **+ Create PO** → **Download a matching test invoice** →
   drop that PDF on Run Invoice. It approves and the new PO closes.
3. **Batch:** drop up to five PDFs from `test_invoices/` at once.
4. **Hand-off to finance:** Dashboard → **Export Approved for ERP (CSV)**.

Open **Process Map** when they ask "walk me through your design": it shows the six stages, which steps are AI
and which are code, the edge cases, and the assumptions, all on one screen.

---

## If something goes wrong on camera

| Symptom | What to say / do |
|---|---|
| Amber "Waking up the backend" banner | "The free server was asleep; it retries on its own." Wait; it clears in under a minute. |
| An upload is rejected as **UNKNOWN_VENDOR** | Expected for vendors not in the master. Add the vendor and a PO in the Ledger. |
| A sample shows **REJECTED · DUPLICATE_INVOICE** | You ran it twice. Click **Reset Demo State** and restart the sequence. |
| Freight Follow-up shows **NEEDS REVIEW** | The rule wasn't saved (check **Learned Policies**), or Reset was clicked after teaching it. |
| Pipeline badge says **Polling fallback** | "The live stream dropped, so it switched to polling; same result." (Fallback exists; not yet seen on a real network.) |
| Gemini error or rate limit | Runs fall back to review rather than guess. Say so; re-run after a few seconds. |
