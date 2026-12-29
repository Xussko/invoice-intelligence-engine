"""Independent payable evidence at multiple positions of the same page."""

import io
from hashlib import sha256

import pypdfium2 as pdf
import pytest
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from invoice_engine.adapters import document, regions
from invoice_engine.adapters.local import Store
from invoice_engine.application.review import Change, Review
from invoice_engine.application.worker import work
from invoice_engine.domain.catalog import Policy
from invoice_engine.domain.contracts import Evidence


def commit(store, owner, jid, edit):
    preview = store.review(owner, jid, edit, True)
    return store.review(owner, jid, edit, decision=preview.decision)


def make_pdf(images=(), native_rows=1, scan=False, *, stamp_text=None):
    stream = io.BytesIO()
    canvas = Canvas(stream, pagesize=(612, 792))
    canvas.setFont("Helvetica", 16)
    for i, s in enumerate(
        [
            "Supplier: Test Paper Works",
            "Invoice Ref: S-122",
            "Date: 2026-09-18",
            "Currency: USD",
            "Product Qty Price",
            *(["Notebooks 1 10.00"] * native_rows),
        ]
    ):
        canvas.drawString(46, 733 - 32 * i, s)

    def stamp(content, x, y, width, height):
        with pdf.PdfDocument(content) as doc:
            image = doc[0].render(scale=3).to_pil().convert("RGB")
        canvas.drawImage(ImageReader(image), x, y, width, height)

    if stamp_text:
        # A narrow single-cell stamp can still change the payable amount.
        layer = io.BytesIO()
        stamp_canvas = Canvas(layer, pagesize=(55, 18))
        stamp_canvas.setFont("Helvetica", 10)
        stamp_canvas.drawString(1, 4, stamp_text)
        stamp_canvas.save()
        stamp(layer.getvalue(), 46, 444, 48, 16)
    for text, base, scale in images:
        part = io.BytesIO()
        row = Canvas(part, pagesize=(500, 60))
        row.setFont("Helvetica", 17)
        row.drawString(10, 24, text)
        row.save()
        stamp(part.getvalue(), 36, base, 500 * scale, 60 * scale)
    canvas.save()
    if not scan:
        return stream.getvalue()
    original = stream.getvalue()
    stream = io.BytesIO()
    canvas = Canvas(stream, pagesize=(612, 792))
    stamp(original, 0, 0, 612, 792)
    canvas.save()
    return stream.getvalue()


@pytest.mark.parametrize("kind", ["native", "scan", "hybrid", "scaled", "repeated"])
def test_same_page_charges_are_counted_once_per_location(tmp_path, kind):
    images = [("Notebooks 1 10.00", 475, 0.8 if kind == "scaled" else 1.0)]
    if kind == "repeated":
        images.append(("Notebooks 1 10.00", 395, 1.0))
    raster = kind in ("hybrid", "scaled", "repeated")
    data = make_pdf(images if raster else [], 1 if raster else 2, kind == "scan")
    store = Store(tmp_path)
    jid = store.submit("tester", "synthetic.pdf", data, Policy.read())
    result = work(store, jid)
    assert store.result("tester", jid) == result
    assert sha256(store.source("tester", jid)).hexdigest() == store.get("tester", jid)["digest"]
    expected = 3 if kind == "repeated" else 2
    assert len(result.InvoiceLineItems) == expected
    assert result.Status == "COMPLETED"
    assert (result.InvoicePreTaxTotals, result.InvoiceTaxTotals, result.InvoicePostTaxTotals) == (
        ("30.00", "1.50", "31.50") if expected == 3 else ("20.00", "1.00", "21.00")
    )
    rows = [line.Evidence[0] for line in result.InvoiceLineItems]
    assert all(ev.Page == 1 and ev.Box for ev in rows)
    assert len({ev.ID for ev in rows}) == expected
    if raster:
        assert rows[0].Source == "native" and rows[1].Source == "ocr"
        assert rows[1].Box and 0.31 < rows[1].Box[1] < 0.40
        assert rows[0].Box and rows[0].Box[3] < rows[1].Box[1]
    with store.tx(False) as db:
        assert db.execute("SELECT COUNT(*) FROM completions").fetchone()[0] == 1


def test_overlay_agreement_and_disagreement(monkeypatch):
    data = make_pdf([("Notebooks 1 10.00", 549, 1)])

    def ocr(image, page):
        return [
            Evidence(
                ID="scan",
                Page=page,
                Source="ocr",
                Text="Notebooks 1 10.00",
                Box=(0.02, 0.40, 0.31, 0.61),
            )
        ]

    monkeypatch.setattr(regions, "recognize", ocr)
    rows = document.extract(data)
    assert sum("Notebooks" in row.Text for row in rows) == 1

    def conflict(image, page):
        return [ocr(image, page)[0].model_copy(update={"Text": "Notebooks 1 19.00"})]

    monkeypatch.setattr(regions, "recognize", conflict)
    from invoice_engine.application.parse import parse

    invoice = parse(document.extract(data))
    assert "unresolved_image_region" in invoice.Issues
    assert any("19.00" in ev.Text and ev.Box for ev in invoice.Fields.values())


def test_unreadable_region_is_sticky_after_edit(tmp_path, monkeypatch):
    from invoice_engine.application import worker

    monkeypatch.setattr(worker, "isolated", document.extract)
    monkeypatch.setattr(regions, "recognize", lambda image, page: [])
    store = Store(tmp_path)
    data = make_pdf([("Notebooks 1 10.00", 475, 1)])
    jid = store.submit("tester", "incomplete.pdf", data, Policy.read())
    r = work(store, jid)
    assert "unresolved_image_region" in r.Issues
    assert any(ev.Source == "ocr" and ev.Box and ev.Page == 1 for ev in r.Fields.values())
    edit = Review(
        expected_version=1,
        reason="Order number checked",
        changes=[Change(field="PurchaseOrder", value="PO8")],
    )
    for result in (r, commit(store, "tester", jid, edit)):
        assert result.Status == "NEEDS_REVIEW" and result.InvoicePostTaxTotals is None
        assert "unresolved_image_region" in result.Issues
    with store.tx(False) as db:
        assert db.execute("SELECT COUNT(*) FROM completions").fetchone()[0] == 0


def test_native_and_small_decorative_mark_skip_ocr(monkeypatch):
    monkeypatch.setattr(regions, "recognize", lambda *_: pytest.fail("unexpected OCR"))
    for images in ([], [("Office", 750, 0.07)]):
        assert len(document.extract(make_pdf(images))) == 6


def test_real_overlay_and_timeout(monkeypatch):
    from subprocess import TimeoutExpired

    from invoice_engine.application.parse import parse

    data = make_pdf([("Notebooks 1 10.00", 549, 1)])
    rows = document.extract(data)
    assert sum("Notebooks" in row.Text for row in rows) == 1
    assert "unresolved_image_region" not in parse(rows).Issues

    def timeout(*args):
        raise TimeoutExpired("tesseract", 20)

    monkeypatch.setattr(regions, "recognize", timeout)
    invoice = parse(document.extract(data))
    assert "unresolved_image_region" in invoice.Issues
    assert any(ev.Box and "failed" in ev.Text for ev in invoice.Fields.values())


def test_small_financial_stamp_is_not_a_logo(tmp_path):
    store = Store(tmp_path)
    data = make_pdf(stamp_text="Tax 9.00")
    jid = store.submit("tester", "stamp.pdf", data, Policy.read())
    result = work(store, jid)
    assert result.Status == "NEEDS_REVIEW" and (
        "tax.mismatch" in result.Issues or "unresolved_image_region" in result.Issues
    )
    assert any(e.Source == "ocr" and e.Box and e.Page == 1 for e in result.Fields.values())
    with store.tx(False) as db:
        assert db.execute("SELECT count(*) FROM completions WHERE job=?", (jid,)).fetchone()[0] == 0
