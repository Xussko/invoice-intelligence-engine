"""Match rendered image regions against the text layer in display coordinates."""

import math
import re
import subprocess
from dataclasses import dataclass

import pypdfium2 as pdf

from invoice_engine.domain.contracts import Evidence

from .ocr import recognize

type Box = tuple[float, float, float, float]
MAX_REGIONS = 16


@dataclass(frozen=True)
class Region:
    box: Box
    uncertain: bool = False


def displayed(page, bounds) -> Box | None:
    """Use the same crop and orientation as PDFium's default page render."""
    left, bottom, right, top = page.get_bbox()
    x1, y1, x2, y2 = bounds
    x1, x2 = (max(0.0, min(1.0, (v - left) / (right - left))) for v in (x1, x2))
    y1, y2 = (max(0.0, min(1.0, (top - v) / (top - bottom))) for v in (y2, y1))
    if x1 >= x2 or y1 >= y2:
        return None
    for _ in range(page.get_rotation() // 90):
        x1, y1, x2, y2 = 1 - y2, x1, 1 - y1, x2
    return x1, y1, x2, y2


def images(page) -> list[Region]:
    """Object bounds inside a form are relative to its parent transformation."""
    transforms = [pdf.PdfMatrix()]
    regions: list[Region] = []
    width, height = page.get_size()
    for obj in page.get_objects(filter=[pdf.raw.FPDF_PAGEOBJ_FORM, pdf.raw.FPDF_PAGEOBJ_IMAGE]):
        parent = transforms[obj.level]
        if obj.type == pdf.raw.FPDF_PAGEOBJ_FORM:
            transforms[obj.level + 1 :] = [obj.get_matrix().multiply(parent)]
            if obj.level < 14:
                continue
        bounds = parent.on_rect(*obj.get_bounds())
        box = displayed(page, bounds)
        if not box:
            continue
        x, y, right, bottom = box
        # A single price or tax stamp can be much narrower than an item.
        # Restrict the decoration shortcut to tiny, thin marks only.
        extent = ((right - x) * width, (bottom - y) * height)
        if max(extent) < 40 and min(extent) < 5:
            continue
        if len(regions) == MAX_REGIONS or obj.type == pdf.raw.FPDF_PAGEOBJ_FORM:
            return [Region((0, 0, 1, 1), uncertain=True)]
        regions.append(Region(box))
    return regions


def overlap(a: Box, b: Box) -> float:
    """Fraction of the smaller observation covered by the intersection."""
    x, y, r, t = a
    u, v, s, h = b
    area = min((r - x) * (t - y), (s - u) * (h - v))
    return max(0, min(r, s) - max(x, u)) * max(0, min(t, h) - max(y, v)) / area if area else 0


def mixed(page, n: int, lines: list[Evidence], regions: list[Region]) -> list[Evidence]:
    # Render once per page. Repeated or overlapping objects cannot multiply
    # the page's pixel allowance or cause an unbounded series of OCR calls.
    raster = page.render(scale=2.5).to_pil().convert("RGB")
    w, h = raster.size
    left = w * h
    merged = lines.copy()
    inspected: set[Box] = set()
    for idx, region in enumerate(regions, 1):
        bounds = region.box
        if bounds in inspected:
            continue
        inspected.add(bounds)
        x, y, right, bottom = bounds
        x0, y0 = int(w * x), int(h * y)
        x1, y1 = math.ceil(w * right), math.ceil(h * bottom)
        pixels = (x1 - x0) * (y1 - y0)

        def unresolved(text: str, box: Box = bounds, index: int = idx):
            merged.append(
                Evidence(ID=f"P{n}U{index}R{len(merged)}", Page=n, Text=text, Box=box, Source="ocr")
            )

        if region.uncertain or pixels > left or not pixels:
            unresolved("Image coverage limit reached. Check source region.")
            continue
        left -= pixels
        try:
            detected = recognize(raster.crop((x0, y0, x1, y1)), n)
        except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
            unresolved("Image recognition failed. Check source region.")
            continue
        if not detected:
            unresolved("Unreadable image. Check for charges in this region.")
        for row in detected:
            if row.Box is None:
                unresolved(row.Text)
                continue
            a, b, c, d = row.Box
            box = (
                (x0 + a * (x1 - x0)) / w,
                (y0 + b * (y1 - y0)) / h,
                (x0 + c * (x1 - x0)) / w,
                (y0 + d * (y1 - y0)) / h,
            )
            neighbors = [ev for ev in merged if ev.Box and overlap(ev.Box, box) >= 0.5]
            if neighbors:
                if not any(
                    row.Text.casefold().split() == ev.Text.casefold().split() for ev in neighbors
                ):
                    unresolved(row.Text, box)
                continue
            if (
                any(line.Box is None for line in lines)
                or row.Quality is not None
                and row.Quality < 85
            ):
                unresolved(row.Text, box)
                continue
            # Header-like artwork can be retained without creating a phantom description.
            if not re.search(r"\d", row.Text) and bottom <= 0.16:
                continue
            merged.append(row.model_copy(update={"ID": f"P{n}I{idx}{row.ID}", "Box": box}))
    return sorted(merged, key=lambda ev: (ev.Box[1], ev.Box[0]) if ev.Box else (1.0, 1.0))
