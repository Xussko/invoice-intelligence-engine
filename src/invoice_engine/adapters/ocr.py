"""Use Tesseract TSV to retain page geometry, including quarter-turn scans."""

import io
import os
import subprocess
import sys
from collections import defaultdict

from PIL import Image

from invoice_engine.domain.contracts import Evidence


def tsv(image: Image.Image) -> str:
    if sys.platform == "win32":
        import tesserocr

        with tesserocr.PyTessBaseAPI(
            path=os.getenv("TESSDATA_PREFIX", ".tessdata"), lang="eng", psm=6
        ) as engine:
            engine.SetImage(image)
            return engine.GetTSVText(0)
    stream = io.BytesIO()
    image.save(stream, "PNG")
    return subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", "eng", "--psm", "6", "tsv"],
        input=stream.getvalue(),
        capture_output=True,
        check=True,
        timeout=20,
    ).stdout.decode()


def recognize(image: Image.Image, page: int) -> list[Evidence]:
    # Invert each CCW transform so boxes always refer to the original preview.
    best = -1.0
    selected: list[Evidence] = []
    for turn in [3, 1, 0, 2] if image.width > image.height else [0, 2, 3, 1]:
        upright = image.rotate(turn * 90, expand=True) if turn else image
        rows: dict[tuple, list] = defaultdict(list)
        scores = []
        for line in tsv(upright).splitlines():
            parts = line.split("\t", 11)
            if len(parts) != 12 or parts[0] != "5" or not parts[11].strip():
                continue
            rows[tuple(parts[1:5])].append(parts)
            scores.append(float(parts[10]))
        if not scores:
            continue
        score = sum(scores) / len(scores)
        if score <= best:
            continue
        best = score
        selected = []
        for group in rows.values():
            points = []
            for word in group:
                x, y, w, h = map(int, word[6:10])
                for u, v in [
                    (x / upright.width, y / upright.height),
                    ((x + w) / upright.width, (y + h) / upright.height),
                ]:
                    for _ in range(turn):
                        u, v = 1 - v, u
                    points.append((u, v))
            xx, yy = zip(*points, strict=True)
            selected.append(
                Evidence(
                    ID=f"P{page}R{len(selected) + 1}",
                    Page=page,
                    Text=" ".join(p[11] for p in group),
                    Box=(min(xx), min(yy), max(xx), max(yy)),
                    Source="ocr",
                    Quality=round(score, 2),
                )
            )
        if score >= 80:
            break
    return selected
