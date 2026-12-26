"""Render the one-page operator decision memo from the committed holdout counts."""

import json
from pathlib import Path

from pypdf import PdfReader
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen.canvas import Canvas


def main():
    report = json.loads(Path("docs/holdout.json").read_text())
    counts = report["counts"]
    path = "docs/brief.pdf"
    c = Canvas(path, pagesize=(612, 792), invariant=1)
    c.setTitle("Ledgerleaf | Invoice review pilot")
    c.setAuthor("Ledgerleaf")
    dark = "#143E35"
    ink = "#1E332E"
    muted = "#536862"

    def text(x, y, s, size=11, font="Helvetica", color=ink):
        c.setFillColor(HexColor(color))
        c.setFont(font, size)
        c.drawString(x, y, s)

    def section(y, title, body):
        text(46, y, title, 17, "Times-Bold", dark)
        for j, line in enumerate(simpleSplit(body, "Helvetica", 11.2, 513)):
            text(46, y - 21 - 15 * j, line, 11.2)

    c.setFillColor(HexColor(dark))
    c.rect(0, 627, 612, 165, fill=1, stroke=0)
    text(46, 751, "LEDGERLEAF     /     ACCOUNTS PAYABLE", 10, "Helvetica-Bold", "#CAEE9D")
    text(46, 705, "Which invoices need a second look?", 32, "Times-Roman", "#FFFFFF")
    text(
        46,
        673,
        "A local trial with 30 synthetic invoices from two unseen layout families.",
        12,
        "Helvetica",
        "#E6F2EC",
    )
    text(
        46,
        651,
        "20 December 2026    /    Offline rules    /    Fictional tax policy",
        10,
        "Helvetica",
        "#C4DAD2",
    )
    for x, value, title in [
        (46, str(counts["auto_correct"]), "correct completions"),
        (233, str(counts["review"]), "sent for review"),
        (420, str(counts["auto_wrong"]), "incorrect approvals"),
    ]:
        text(x, 571, value, 33, "Times-Bold", dark)
        text(x, 551, title, 11, "Helvetica", muted)
    c.setStrokeColor(HexColor("#D3E0D9"))
    c.line(46, 528, 566, 528)
    section(
        499,
        "Why a clerk would use it",
        "A line description may be vague, a document may repeat an earlier invoice, or the printed total may disagree with the calculation. A clerk needs a reason to pause and a fast way to verify the source before passing a record downstream.",
    )
    section(
        398,
        "What the clerk can check",
        "Select a product beside the original page to locate the wording. Check its category against the saved catalog. The calculator rounds each line before adding tax and flags even a one-cent difference. A correction needs a reason and a preview. Both versions remain available.",
    )
    section(
        297,
        "What the trial found",
        "The system caught all six expected holds. Two skewed pages and one JPEG also went to review. It recovered all 136 product descriptions, yet the JPEG lost a numeric value. Two unknown products kept their tax unresolved. In total, 27 of 30 sets of amounts matched exactly.",
    )
    section(
        195,
        "Where the evidence stops",
        "The sample uses a small product vocabulary and invented rates. Each file ran locally with a fresh parser. Median processing took 1.34 seconds and the 95th percentile was 2.12 seconds. These figures do not measure live model quality, cloud reliability or customer savings.",
    )
    c.setFillColor(HexColor("#E9F2E5"))
    c.roundRect(40, 39, 532, 71, 9, fill=1, stroke=0)
    text(54, 86, "Recommendation", 11, "Helvetica-Bold", dark)
    text(
        54,
        67,
        "Keep a reviewer in control. Test more varied scans and supplier descriptions before",
        11,
    )
    text(
        54,
        52,
        "considering wider use. Verify the paid integration in a separately approved sandbox.",
        11,
    )
    c.save()
    assert len(PdfReader(path).pages) == 1


if __name__ == "__main__":
    main()
