# Test invoices

Regenerate with `cd backend && python -m scripts.generate_test_invoices`. Run them in numeric order
after `POST /api/reset-demo` (order matters: 03 consumes the rest of PO-2026-1002).

| File | Expected | Scenario |
|---|---|---|
| 01_happy_path_apex_PO-1001.pdf | APPROVED | Exact match against PO-2026-1001 (draws it down to CLOSED) |
| 02_near_duplicate_blueriver.pdf | NEEDS_REVIEW | Re-bill of historical INV-8841 under transposed number INV-8814 |
| 03_split_po_blueriver_second_half.pdf | APPROVED | Second 50% of PO-2026-1002 (split billing) |
| 04_implicit_po_cobalt.pdf | APPROVED | No PO number; inferred as PO-2026-1003, not decoy PO-2026-1005 |
| 05_closed_po_northfield.pdf | REJECTED | Billed against closed/expired PO-2026-1004 |
| 06_suspended_vendor_meridian.pdf | REJECTED | SUSPENDED vendor, plus remit account changed |
| 07_math_error_cobalt.pdf | NEEDS_REVIEW | Total Due overstated by 50.00 |
| 08_freight_variance_cobalt.pdf | NEEDS_REVIEW | 60.00 freight not on PO (tolerance 36.00). Good HITL demo: approve with "accept freight up to $75" |
| 09_scanned_cobalt_vision.pdf | APPROVED live / NEEDS_REVIEW offline | Image-only scan, VISION_OCR path ($900 on PO-2026-1005) |
| 10_freight_followup_cobalt.pdf | APPROVED after 08's rule / NEEDS_REVIEW before | New Cobalt invoice, no PO number, 60.00 freight: proves the learned $75 freight limit |
| 11_bundled_sales_tax_northfield.pdf | APPROVED | One bundled line for itemised PO-2026-1007, 8.25% sales tax on top; drawn down net of tax (6,600.00) |
| 12_vat_inclusive_apex.pdf | APPROVED | Prices include 20% VAT; total = subtotal; PO-2026-1008 drawn net of VAT (3,600.00) |
| 13_email_missing_number_and_date_cobalt.eml | NEEDS_REVIEW | Vendor email with the invoice attached; no invoice number or date printed |

Uploading any file twice is rejected as an exact duplicate (SHA-256).
