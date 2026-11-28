"""Render realistic demo invoices with reportlab (and image-only 'scanned' variants)."""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from decimal import Decimal

import pymupdf
from PIL import Image, ImageFilter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from .money import fmt_money, to_money

BUYER = ["Northstar Manufacturing India Pvt. Ltd.", "Accounts Payable", "Hinjawadi Phase 2, Pune 411057"]


def fmt(d: Decimal) -> str:
    return fmt_money(d).replace("₹", "")  # the PDF font has no rupee glyph


@dataclass
class InvoiceSpec:
    vendor_name: str
    vendor_address: str
    tax_id: str
    invoice_number: str | None  # None = missing on the document (edge case)
    invoice_date: str | None
    due_date: str
    po_number: str | None
    lines: list[tuple[str, str, str, str]]  # sku, description, qty, unit_price
    bank_last4: str
    currency: str = "INR"
    tax: str = "0.00"
    freight: str = "0.00"
    subtotal_override: str | None = None
    total_override: str | None = None
    notes: list[str] = field(default_factory=list)
    tax_label: str = "GST:"
    tax_inclusive: bool = False  # prices already include the tax shown (GST-inclusive)


def render_pdf(spec: InvoiceSpec) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4, invariant=1)
    w, h = A4
    y = h - 60

    c.setFont("Helvetica-Bold", 16)
    c.drawString(50, y, spec.vendor_name)
    c.setFont("Helvetica", 9)
    c.drawString(50, y - 14, spec.vendor_address)
    c.drawString(50, y - 26, f"GSTIN: {spec.tax_id}")
    c.setFont("Helvetica-Bold", 22)
    c.setFillColor(colors.HexColor("#1f3a5f"))
    c.drawRightString(w - 50, y, "TAX INVOICE")
    c.setFillColor(colors.black)

    y -= 70
    c.setFont("Helvetica", 10)
    meta = []
    if spec.invoice_number:
        meta.append(f"Invoice Number: {spec.invoice_number}")
    if spec.invoice_date:
        meta.append(f"Invoice Date: {spec.invoice_date}")
    meta.append(f"Due Date: {spec.due_date}")
    if spec.po_number:
        meta.append(f"PO Number: {spec.po_number}")
    meta.append(f"Currency: {spec.currency}")
    for i, m in enumerate(meta):
        c.drawString(330, y - i * 14, m)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(50, y, "Bill To:")
    c.setFont("Helvetica", 10)
    for i, b in enumerate(BUYER):
        c.drawString(50, y - 14 * (i + 1), b)

    y -= 100
    c.setFillColor(colors.HexColor("#e8eef6"))
    c.rect(45, y - 4, w - 90, 18, fill=1, stroke=0)
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(50, y + 2, "SKU")
    c.drawString(135, y + 2, "Description")
    c.drawRightString(400, y + 2, "Qty")
    c.drawRightString(480, y + 2, "Unit Price")
    c.drawRightString(w - 55, y + 2, "Amount")
    c.setFont("Helvetica", 9)
    subtotal = Decimal("0.00")
    for sku, desc, qty, unit in spec.lines:
        y -= 18
        amount = to_money(Decimal(qty) * Decimal(unit))
        subtotal += amount
        c.drawString(50, y, sku)
        c.drawString(135, y, desc)
        c.drawRightString(400, y, qty)
        c.drawRightString(480, y, fmt(Decimal(unit)))
        c.drawRightString(w - 55, y, fmt(amount))
    c.line(45, y - 8, w - 45, y - 8)

    stated_sub = Decimal(spec.subtotal_override) if spec.subtotal_override else subtotal
    tax, freight = Decimal(spec.tax), Decimal(spec.freight)
    total = Decimal(spec.total_override) if spec.total_override else (
        stated_sub + freight if spec.tax_inclusive else stated_sub + tax + freight)
    y -= 30
    rows = [("Subtotal:", stated_sub), (spec.tax_label, tax), ("Shipping/Freight:", freight)]
    for label, val in rows:
        c.drawString(380, y, label)
        c.drawRightString(w - 55, y, fmt(val))
        y -= 15
    c.setFont("Helvetica-Bold", 11)
    c.drawString(380, y - 4, "Total Due:")
    c.drawRightString(w - 55, y - 4, f"{spec.currency} {fmt(total)}")

    c.setFont("Helvetica", 9)
    y -= 50
    c.drawString(50, y, f"Payment terms: due by {spec.due_date}. Remit by NEFT/RTGS to account ending {spec.bank_last4}.")
    for i, n in enumerate(spec.notes):
        c.drawString(50, y - 14 * (i + 1), n)
    c.showPage()
    c.save()
    return buf.getvalue()


def to_scanned(pdf_bytes: bytes, dpi: int = 110) -> bytes:
    """Rasterise, rotate slightly, blur: an image-only PDF with no text layer."""
    src = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    out = pymupdf.open()
    for page in src:
        pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
        img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("L")
        img = img.rotate(0.8, expand=True, fillcolor=255).filter(ImageFilter.GaussianBlur(0.6))
        png = io.BytesIO()
        img.save(png, format="PNG")
        p = out.new_page(width=page.rect.width, height=page.rect.height)
        p.insert_image(p.rect, stream=png.getvalue())
    return out.tobytes(deflate=True)
