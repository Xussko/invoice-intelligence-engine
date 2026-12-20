"""Use visible page text only. Store evidence in top-left display coordinates."""

import re
from contextlib import closing
from pathlib import Path

import pypdfium2 as pdf

from invoice_engine.domain.contracts import Evidence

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
    w, h = page.get_size()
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
            if not page.get_rotation() and raw.isascii():
                coords = [
                    text.get_charbox(j) for j in range(m.start(), m.end()) if not raw[j].isspace()
                ]
                x1 = max(0, min(c[0] for c in coords) / w)
                y1 = max(0, 1 - max(c[3] for c in coords) / h)
                x2 = min(1, max(c[2] for c in coords) / w)
                y2 = min(1, 1 - min(c[1] for c in coords) / h)
                if x1 < x2 and y1 < y2:
                    box = (x1, y1, x2, y2)
            lines.append(Evidence(ID=f"P{n}R{len(lines) + 1}", Page=n, Text=value, Box=box))
    return lines


def extract(data: bytes) -> list[Evidence]:
    if len(data) > MAX_FILE or not data.startswith(b"%PDF-"):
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
                rows.extend(native(page, i + 1))
            return rows
    except pdf.PdfiumError as exc:
        raise InvalidDocument("Unreadable or locked PDF") from exc
