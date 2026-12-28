"""Use visible page text only. Store evidence in top-left display coordinates."""

import io
import re
from contextlib import closing
from pathlib import Path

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


def extract(data: bytes) -> list[Evidence]:
    if len(data) > MAX_FILE:
        raise InvalidDocument("File exceeds 3 MiB")
    if data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")):
        try:
            with Image.open(io.BytesIO(data), formats=["PNG", "JPEG"]) as image:
                if (
                    max(image.size) > 8000
                    or image.width * image.height > 16000000
                    or getattr(image, "n_frames", 1) != 1
                ):
                    raise InvalidDocument("Unsupported image dimensions")
                rgb = ImageOps.exif_transpose(image).convert("RGB")
        except (OSError, Image.DecompressionBombError, ValueError) as exc:
            raise InvalidDocument("Invalid raster image") from exc
        return recognize(rgb, 1)
    if not data.startswith(b"%PDF-"):
        raise InvalidDocument("Expected a PDF up to 3 MiB")
    try:
        with pdf.PdfDocument(data) as doc:
            if not 1 <= len(doc) <= 10:
                raise InvalidDocument("Expected 1 to 10 pages")
            rows = []
            budget = MAX_PIXELS
            for i in range(len(doc)):
                page = doc[i]
                w, h = page.get_size()
                budget -= int(w * h * 6.25)
                if min(w, h) < 10 or max(w, h) > 3200 or budget < 0:
                    raise InvalidDocument("Page dimensions exceed limit")
                lines = native(page, i + 1)
                if lines and (regions := images(page)):
                    lines = mixed(page, i + 1, lines, regions)
                elif sum(len(l.Text) for l in lines) < 40 or any("\ufffd" in l.Text for l in lines):
                    raster = page.render(scale=2.5).to_pil().convert("RGB")
                    lines = recognize(raster, i + 1) or lines
                rows.extend(lines)
            return rows
    except pdf.PdfiumError as exc:
        raise InvalidDocument("Unreadable or locked PDF") from exc
