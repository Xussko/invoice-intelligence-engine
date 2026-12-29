"""Use visible page text only. Store evidence in top-left display coordinates."""

import io
import re
from contextlib import closing, contextmanager
from math import isfinite
from pathlib import Path
from threading import Lock

import pypdfium2 as pdf
from PIL import Image, ImageOps

from invoice_engine.domain.contracts import Evidence

from .ocr import recognize
from .regions import displayed, images, mixed

MAX_FILE = 3 * 1024 * 1024
MAX_PIXELS = 50_000_000


class InvalidDocument(ValueError):
    pass


def read(path: Path) -> bytes:
    with path.open("rb") as f:
        data = f.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise InvalidDocument("File exceeds 3 MiB")
    return data


def native(page, n: int) -> list[Evidence]:
    with closing(page.get_textpage()) as text:
        if text.count_chars() > 60000:
            raise InvalidDocument("Page text limit")
        raw = text.get_text_range()
        lines: list[Evidence] = []
        for m in re.finditer(r"[^\r\n]+", raw):
            value = m[0].strip()
            if not value:
                continue
            box = None
            if raw.isascii():
                coords = [
                    text.get_charbox(j) for j in range(m.start(), m.end()) if not raw[j].isspace()
                ]
                box = displayed(
                    page,
                    (
                        min(c[0] for c in coords),
                        min(c[1] for c in coords),
                        max(c[2] for c in coords),
                        max(c[3] for c in coords),
                    ),
                )
            lines.append(Evidence(ID=f"P{n}R{len(lines) + 1}", Page=n, Text=value, Box=box))
    return lines


# PDFium is process-global. API previews share a process across request threads.
_render_lock = Lock()


@contextmanager
def checked_pdf(data: bytes):
    if len(data) > MAX_FILE or not data.startswith(b"%PDF-"):
        raise InvalidDocument("Expected a PDF up to 3 MiB")
    try:
        with pdf.PdfDocument(data) as doc:
            if not 1 <= len(doc) <= 10:
                raise InvalidDocument("Expected 1 to 10 pages")
            # Check the full document before allocating a bitmap for any page.
            budget = MAX_PIXELS
            for i in range(len(doc)):
                with closing(doc[i]) as page:
                    w, h = page.get_size()
                    if not (isfinite(w) and isfinite(h) and min(w, h) >= 10 and max(w, h) <= 3200):
                        raise InvalidDocument("Unsupported page dimensions")
                    budget -= w * h * 6.25
                    if budget < 0:
                        raise InvalidDocument("Document pixel budget exceeded")
            yield doc
    except pdf.PdfiumError as exc:
        raise InvalidDocument("Unreadable or locked PDF") from exc


@contextmanager
def checked_image(data: bytes):
    if len(data) > MAX_FILE or not data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")):
        raise InvalidDocument("Expected a PNG or JPEG up to 3 MiB")
    try:
        with Image.open(io.BytesIO(data), formats=["PNG", "JPEG"]) as image:
            if (
                max(image.size) > 8000
                or image.width * image.height > 16000000
                or getattr(image, "n_frames", 1) != 1
            ):
                raise InvalidDocument("Unsupported image dimensions")
            yield image
    except (OSError, Image.DecompressionBombError, ValueError) as exc:
        raise InvalidDocument("Invalid raster image") from exc


def preview_image(data: bytes, page: int):
    if data.startswith(b"%PDF-"):
        with _render_lock, checked_pdf(data) as doc:
            if not 1 <= page <= len(doc):
                raise IndexError
            with closing(doc[page - 1]) as source:
                scale = min(1.65, 1600 / source.get_width(), 2000 / source.get_height())
                image = source.render(scale=scale).to_pil().convert("RGB")
                count = len(doc)
    else:
        if page != 1:
            raise IndexError
        with checked_image(data) as source_image:
            source_image.draft("RGB", (1600, 2000))
            image = ImageOps.exif_transpose(source_image).convert("RGB")
            count = 1
    image.thumbnail((1600, 2000))
    return image, count


def extract(data: bytes) -> list[Evidence]:
    if not data.startswith(b"%PDF-"):
        with checked_image(data) as image:
            rgb = ImageOps.exif_transpose(image).convert("RGB")
        return recognize(rgb, 1)
    with checked_pdf(data) as doc:
        rows = []
        for i in range(len(doc)):
            with closing(doc[i]) as page:
                lines = native(page, i + 1)
                if lines and (regions := images(page)):
                    lines = mixed(page, i + 1, lines, regions)
                elif sum(len(l.Text) for l in lines) < 40 or any("\ufffd" in l.Text for l in lines):
                    raster = page.render(scale=2.5).to_pil().convert("RGB")
                    lines = recognize(raster, i + 1) or lines
                rows.extend(lines)
        return rows
