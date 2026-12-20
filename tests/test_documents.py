import io

import pytest
from pypdf import PdfWriter

from invoice_engine.adapters.document import MAX_FILE, InvalidDocument, extract
from invoice_engine.application.parse import number, parse, parse_date
from invoice_engine.lab.generate import render


@pytest.mark.parametrize(("variant", "n"), [("scan", 4), ("mixed", 5), ("rotated", 6), ("jpeg", 4)])
def test_page_provenance(variant, n):
    data, facts = render(n, 42, "standard", variant)
    rows = extract(data)
    doc = parse(rows)
    assert doc.InvoiceID == facts["InvoiceID"]
    assert len(doc.Items) == len(facts["items"])
    assert doc.Items[-1].Evidence[0].Source == "ocr"
    assert all(i.Evidence[0].Box for i in doc.Items)
    if variant == "mixed":
        assert doc.Items[0].Evidence[0].Source == "native"
        assert doc.Items[-1].Evidence[0].Page == 2
    if n == 4:
        assert "Notebook computer" in [i.Description for i in doc.Items]


def test_wrapped_and_uncertain():
    data, _ = render(14, 42, "wrapped", "native")
    assert len(parse(extract(data)).Items[1].Evidence) == 2
    assert parse_date("01/02/2026") is None
    assert number("1,025") is None
    assert number("1.025,75") == "1025.75"
    assert number("5.005", True) is None


@pytest.mark.parametrize(
    "data", [b"", b"MZ", b"%PDF-invalid", b"\xff\xd8\xffjunk", b"%PDF-" + b"x" * MAX_FILE]
)
def test_bad_bytes(data):
    with pytest.raises(InvalidDocument):
        extract(data)


@pytest.mark.parametrize("pages", [1, 11])
def test_locked_or_too_many(pages):
    doc = PdfWriter()
    for _ in range(pages):
        doc.add_blank_page(600, 800)
    if pages == 1:
        doc.encrypt("synthetic")
    buf = io.BytesIO()
    doc.write(buf)
    with pytest.raises(InvalidDocument):
        extract(buf.getvalue())
