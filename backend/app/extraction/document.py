"""Turn an uploaded file into either text (text-layer PDFs) or page images (scans/photos)."""
from __future__ import annotations

import io
from dataclasses import dataclass, field

from ..config import get_settings

settings = get_settings()

PDF_MIME = "application/pdf"
IMAGE_MIMES = {"image/png", "image/jpeg", "image/jpg", "image/webp", "image/gif", "image/heic", "image/heif", "image/tiff"}
ALLOWED_MIMES = {PDF_MIME} | IMAGE_MIMES
MAX_FILE_BYTES = 20 * 1024 * 1024


@dataclass
class PreparedDocument:
    method: str  # "text" | "vision"
    text: str = ""
    images: list[tuple[str, bytes]] = field(default_factory=list)  # (media_type, bytes)
    page_count: int = 1


def sniff_mime(data: bytes, declared: str | None, filename: str = "") -> str:
    if data[:4] == b"%PDF":
        return PDF_MIME
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] in (b"II*\x00", b"MM\x00*"):
        return "image/tiff"
    if data[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1", b"ftypheif"):
        return "image/heic"
    declared = (declared or "").lower()
    return declared if declared in ALLOWED_MIMES else "application/octet-stream"


def _normalize_image(data: bytes, mime: str) -> tuple[str, bytes]:
    """Vision APIs accept png/jpeg/webp/gif. Convert others (tiff/heic) and shrink huge photos."""
    from PIL import Image, ImageOps

    try:
        img = Image.open(io.BytesIO(data))
    except Exception:
        return mime, data
    img = ImageOps.exif_transpose(img)  # phone photos come in rotated
    needs_convert = mime not in {"image/png", "image/jpeg", "image/webp", "image/gif"}
    too_big = max(img.size) > 2400 or len(data) > 4_500_000
    if not needs_convert and not too_big:
        return mime, data
    img.thumbnail((2400, 2400))
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=88)
    return "image/jpeg", buf.getvalue()


def _render_pdf_pages(data: bytes, max_pages: int) -> list[tuple[str, bytes]]:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(data)
    images = []
    for i in range(min(len(pdf), max_pages)):
        page = pdf[i]
        bitmap = page.render(scale=2.0)  # ~144 dpi, good for OCR-quality reading
        pil = bitmap.to_pil()
        if pil.mode != "RGB":
            pil = pil.convert("RGB")
        buf = io.BytesIO()
        pil.save(buf, format="JPEG", quality=85)
        images.append(("image/jpeg", buf.getvalue()))
    return images


def prepare(data: bytes, mime: str) -> PreparedDocument:
    if mime in IMAGE_MIMES:
        return PreparedDocument(method="vision", images=[_normalize_image(data, mime)], page_count=1)

    if mime != PDF_MIME:
        raise ValueError(f"Unsupported file type: {mime}")

    import pdfplumber

    with pdfplumber.open(io.BytesIO(data)) as pdf:
        page_count = len(pdf.pages)
        parts = []
        for i, page in enumerate(pdf.pages[: settings.max_pages]):
            text = page.extract_text(layout=True) or ""
            tables = page.extract_tables() or []
            table_txt = "\n".join(
                " | ".join((c or "").strip() for c in row) for t in tables for row in t if row
            )
            parts.append(f"--- Page {i + 1} ---\n{text}")
            if table_txt:
                parts.append(f"[Tables on page {i + 1}]\n{table_txt}")
        full = "\n".join(parts).strip()

    # Real text layer? A scan with an empty/garbage OCR layer falls through to vision.
    alnum = sum(ch.isalnum() for ch in full)
    if alnum >= settings.min_text_chars:
        return PreparedDocument(method="text", text=full, page_count=page_count)
    return PreparedDocument(method="vision", images=_render_pdf_pages(data, settings.max_pages), page_count=page_count)
