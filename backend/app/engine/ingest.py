"""Stage 1: Ingestion & triage. Validate the PDF, hash it, decide TEXT_NATIVE vs VISION_OCR."""

from __future__ import annotations

import hashlib

import pymupdf

from ..config import get_settings
from ..models import ExtractionMode, StageStatus
from .context import RunContext, Severity, StageResult

STAGE = "INGEST"
MIN_TEXT_CHARS = 100
OCR_DPI = 200
MAX_OCR_PAGES = 5


class IngestError(ValueError):
    pass


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def validate_pdf_bytes(data: bytes) -> None:
    limit = get_settings().max_upload_mb * 1024 * 1024
    if not data:
        raise IngestError("Empty file")
    if len(data) > limit:
        raise IngestError(f"File is {len(data):,} bytes; limit is {limit:,} bytes")
    if not data.lstrip()[:5].startswith(b"%PDF-"):
        raise IngestError("Not a PDF (missing %PDF- header)")
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise IngestError(f"Corrupt or unreadable PDF ({exc.__class__.__name__})") from exc
    try:
        if doc.page_count < 1:
            raise IngestError("PDF has no pages")
        if doc.is_encrypted:
            raise IngestError("PDF is password protected; upload an unlocked copy")
    finally:
        doc.close()


def layout_text(page: pymupdf.Page) -> str:
    """Reconstruct visual rows: words on the same baseline joined, wide gaps become 2+ spaces.

    Keeps table columns separable, which helps both Gemini and the offline parser.
    """
    words = page.get_text("words")  # x0, y0, x1, y1, word, block, line, word_no
    rows: dict[int, list[tuple[float, float, str]]] = {}
    for x0, y0, x1, _y1, w, *_ in words:
        key = round(y0 / 3)
        rows.setdefault(key, []).append((x0, x1, w))
    out = []
    for key in sorted(rows):
        parts = sorted(rows[key])
        line, last_x1 = "", None
        for x0, x1, w in parts:
            if last_x1 is None:
                line = w
            else:
                line += ("    " if x0 - last_x1 > 12 else " ") + w
            last_x1 = x1
        out.append(line)
    return "\n".join(out)


async def run(ctx: RunContext) -> StageResult:
    try:
        validate_pdf_bytes(ctx.pdf_bytes)
        doc = pymupdf.open(stream=ctx.pdf_bytes, filetype="pdf")
    except IngestError as exc:
        ctx.flag("INVALID_FILE", Severity.BLOCK, STAGE, str(exc))
        return StageResult(StageStatus.FAILED, {"error": str(exc)})
    except Exception as exc:  # corrupt PDF
        ctx.flag("INVALID_FILE", Severity.BLOCK, STAGE, f"Unreadable PDF: {exc}")
        return StageResult(StageStatus.FAILED, {"error": f"Unreadable PDF: {exc}"})

    ctx.file_hash = sha256(ctx.pdf_bytes)
    ctx.page_count = doc.page_count
    if doc.is_encrypted:
        ctx.flag("INVALID_FILE", Severity.BLOCK, STAGE, "PDF is password protected")
        return StageResult(StageStatus.FAILED, {"error": "encrypted"})

    ctx.text = "\n\n".join(layout_text(p) for p in doc)
    char_count = len("".join(ctx.text.split()))
    if char_count < MIN_TEXT_CHARS:
        ctx.extraction_mode = ExtractionMode.VISION_OCR
        for page in list(doc)[:MAX_OCR_PAGES]:
            ctx.page_images.append(page.get_pixmap(dpi=OCR_DPI).tobytes("png"))
        ctx.text = ""
    else:
        ctx.extraction_mode = ExtractionMode.TEXT_NATIVE

    return StageResult(StageStatus.PASSED, {
        "file_hash": ctx.file_hash,
        "bytes": len(ctx.pdf_bytes),
        "pages": ctx.page_count,
        "text_chars": char_count,
        "extraction_mode": ctx.extraction_mode.value,
        "ocr_images": len(ctx.page_images),
    })
