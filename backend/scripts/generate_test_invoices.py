"""Generate the demo invoice set into /test_invoices. Run from backend/: python -m scripts.generate_test_invoices"""

from __future__ import annotations

import json
from pathlib import Path

from app.invoice_pdf import InvoiceSpec, render_pdf, to_scanned

OUT = Path(__file__).resolve().parents[2] / "test_invoices"

APEX = ("Apex Industrial Supplies Inc.", "455 Foundry Rd, Gary, IN 46402", "84-3920117")
BLUE = ("BlueRiver Logistics LLC", "88 Riverside Pkwy, Memphis, TN 38103", "47-1856302")
COBALT = ("Cobalt Cloud Services Inc.", "2100 Market St, Suite 900, San Francisco, CA 94114", "93-2271548")
NORTH = ("Northfield Office Interiors Co.", "17 Mill Pond Ln, Grand Rapids, MI 49503", "26-7714093")
MERIDIAN = ("Meridian Trade Partners Ltd.", "Unit 4, Harbour Point, Newark, NJ 07114", "61-4408825")


def spec(v, **kw) -> InvoiceSpec:
    return InvoiceSpec(vendor_name=v[0], vendor_address=v[1], tax_id=v[2], **kw)


CASES = [
    ("01_happy_path_apex_PO-1001.pdf", "APPROVED", "Exact 3-way match against PO-2026-1001",
     spec(APEX, invoice_number="INV-AX-55120", invoice_date="2026-11-20", due_date="2026-12-20",
          po_number="PO-2026-1001", bank_last4="4417", lines=[
              ("SAF-HLM-01", "ANSI Type II safety helmet", "200", "18.50"),
              ("SAF-VST-02", "Class 2 hi-vis vest", "200", "12.25"),
              ("SAF-BT-07", "Steel-toe work boot", "50", "89.00")])),
    ("02_near_duplicate_blueriver.pdf", "NEEDS_REVIEW", "Re-bill of INV-8841 under transposed number INV-8814",
     spec(BLUE, invoice_number="INV-8814", invoice_date="2026-11-10", due_date="2026-12-25",
          po_number="PO-2026-1002", bank_last4="9082", lines=[
              ("FRT-LTL-Q4", "LTL freight, Chicago-Dallas lane - Oct/Nov", "1.5", "6000.00"),
              ("FRT-WHS-Q4", "Cross-dock warehousing - Oct/Nov", "1.5", "2000.00")])),
    ("03_split_po_blueriver_second_half.pdf", "APPROVED", "Second 50% of PO-2026-1002 (split billing, closes the PO). Run after 02.",
     spec(BLUE, invoice_number="INV-8902", invoice_date="2026-11-26", due_date="2027-01-10",
          po_number="PO-2026-1002", bank_last4="9082", lines=[
              ("FRT-LTL-Q4", "LTL freight, Chicago-Dallas lane - Dec/Jan", "1.5", "6000.00"),
              ("FRT-WHS-Q4", "Cross-dock warehousing - Dec/Jan", "1.5", "2000.00")])),
    ("04_implicit_po_cobalt.pdf", "APPROVED", "No PO number printed; must be inferred as PO-2026-1003 (not decoy 1005)",
     spec(COBALT, invoice_number="CC-2026-3391", invoice_date="2026-11-21", due_date="2026-12-21",
          po_number=None, bank_last4="3356", lines=[
              ("CLD-RI-12M", "Reserved compute, 12-month commitment", "1", "8400.00"),
              ("CLD-BKP-TB", "Managed backup storage (TB-month)", "20", "45.00"),
              ("CLD-SUP-PRM", "Premium support, annual", "1", "1200.00")])),
    ("05_closed_po_northfield.pdf", "REJECTED", "Billed against closed/expired PO-2026-1004",
     spec(NORTH, invoice_number="NOI-77810", invoice_date="2026-11-18", due_date="2027-01-17",
          po_number="PO-2026-1004", bank_last4="6620", lines=[
              ("FUR-DSK-SS", "Sit-stand desk, 60in", "5", "480.00")])),
    ("06_suspended_vendor_meridian.pdf", "REJECTED", "Valid PO-2026-1006 but vendor SUSPENDED; remit account changed",
     spec(MERIDIAN, invoice_number="MTP-10442", invoice_date="2026-11-19", due_date="2026-12-19",
          po_number="PO-2026-1006", bank_last4="7731", lines=[
              ("PKG-CRT-L", "Corrugated shipping cartons, large (100)", "45", "155.00"),
              ("PKG-PLT-W", "Heat-treated wooden pallets", "60", "48.25")])),
    ("07_math_error_cobalt.pdf", "NEEDS_REVIEW", "Total Due overstated by 50.00 vs subtotal + tax + freight",
     spec(COBALT, invoice_number="CC-2026-3420", invoice_date="2026-11-24", due_date="2026-12-24",
          po_number="PO-2026-1005", bank_last4="3356", total_override="4350.00", lines=[
              ("SAAS-OBS-SEAT", "Observability platform seat, annual", "50", "36.00"),
              ("SAAS-ONB", "Onboarding & migration services", "1", "2500.00")])),
    ("08_freight_variance_cobalt.pdf", "NEEDS_REVIEW", "Partial bill with 60.00 freight not on PO (tolerance 36.00)",
     spec(COBALT, invoice_number="CC-2026-3433", invoice_date="2026-11-25", due_date="2026-12-25",
          po_number="PO-2026-1005", bank_last4="3356", freight="60.00", lines=[
              ("SAAS-OBS-SEAT", "Observability platform seat, annual", "50", "36.00")])),
    ("09_scanned_cobalt_vision.pdf", "APPROVED (live) / NEEDS_REVIEW (offline)",
     "Image-only scan -> VISION_OCR path; partial bill of PO-2026-1005 (leaves room for 08 and 10)",
     spec(COBALT, invoice_number="CC-2026-3401", invoice_date="2026-11-22", due_date="2026-12-22",
          po_number="PO-2026-1005", bank_last4="3356", lines=[
              ("SAAS-OBS-SEAT", "Observability platform seat, annual", "25", "36.00")])),
    ("10_freight_followup_cobalt.pdf", "NEEDS_REVIEW before rule / APPROVED after rule",
     "Next Cobalt invoice with 60.00 freight and no PO number: implicit match to PO-2026-1005 + learned freight rule",
     spec(COBALT, invoice_number="CC-2026-3499", invoice_date="2026-11-27", due_date="2026-12-27",
          po_number=None, bank_last4="3356", freight="60.00", lines=[
              ("SAAS-OBS-SEAT", "Observability platform seat, annual", "25", "36.00")])),
    ("11_bundled_sales_tax_northfield.pdf", "APPROVED",
     "One bundled line for itemised PO-2026-1007 + 8.25% sales tax on top: bundle matched to the PO, drawn down net of tax",
     spec(NORTH, invoice_number="NOI-78102", invoice_date="2026-11-26", due_date="2027-01-25",
          po_number="PO-2026-1007", bank_last4="6620", tax="544.50", tax_label="Sales Tax (8.25%):", lines=[
              ("BNDL-WS", "Workstation refresh package (chairs, monitor arms, assembly)", "1", "6600.00")])),
    ("12_vat_inclusive_apex.pdf", "APPROVED",
     "Prices include 20% VAT (embedded tax): total = subtotal; goods compared to PO-2026-1008 net of VAT",
     spec(APEX, invoice_number="INV-AX-55188", invoice_date="2026-11-26", due_date="2026-12-26",
          po_number="PO-2026-1008", bank_last4="4417", tax="720.00", tax_label="VAT 20% (included):",
          tax_inclusive=True, notes=["All prices include VAT at 20%."], lines=[
              ("SAF-JKT-04", "Insulated hi-vis winter jacket (VAT incl.)", "40", "108.00")])),
    ("13_email_missing_number_and_date_cobalt.eml", "NEEDS_REVIEW",
     "No invoice number and no invoice date printed: flagged MISSING_FIELDS, vendor asked to reissue. "
     "Also shipped as an email (.eml) to show inbox intake.",
     spec(COBALT, invoice_number=None, invoice_date=None, due_date="2026-12-28",
          po_number="PO-2026-1005", bank_last4="3356", lines=[
              ("SAAS-OBS-SEAT", "Observability platform seat, annual", "15", "36.00")])),
]


def _as_email(pdf: bytes, s: InvoiceSpec) -> bytes:
    """Wrap the invoice PDF in a realistic vendor email, as it would land in the AP inbox."""
    from email.message import EmailMessage

    msg = EmailMessage()
    msg["From"] = "Cobalt Cloud Billing <billing@cobaltcloud.example>"
    msg["To"] = "ap@northstar-mfg.example"
    msg["Subject"] = "Invoice for additional observability seats"
    msg["Date"] = "Fri, 27 Nov 2026 09:14:00 -0800"
    msg["Message-ID"] = "<inv-seats-15@cobaltcloud.example>"
    msg.set_content("Hi AP team,\n\nPlease find attached our invoice for the 15 additional observability seats "
                    "under PO-2026-1005.\n\nThanks,\nCobalt Cloud Billing")
    msg.add_attachment(pdf, maintype="application", subtype="pdf", filename="Cobalt_invoice_seats.pdf")
    return msg.as_bytes(policy=msg.policy.clone(linesep="\r\n"))


def main() -> None:
    OUT.mkdir(exist_ok=True)
    manifest = []
    for name, expected, why, s in CASES:
        pdf = render_pdf(s)
        if "scanned" in name:
            pdf = to_scanned(pdf)
        if name.endswith(".eml"):
            (OUT / name).write_bytes(_as_email(pdf, s))
        else:
            (OUT / name).write_bytes(pdf)
        manifest.append({"file": name, "expected": expected, "scenario": why})
        print(f"{name:45s} {expected}")
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
