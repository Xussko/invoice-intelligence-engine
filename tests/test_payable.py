"""Examples use independent facts, including ambiguous table boundaries."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from invoice_engine.application.classify import offline
from invoice_engine.application.parse import parse
from invoice_engine.application.review import Change, Review, correct
from invoice_engine.domain.catalog import Policy
from invoice_engine.domain.contracts import Evidence
from invoice_engine.domain.money import reconcile


def read(*extra, table=("Product Qty Price", "Notebooks 1 10.00")):
    rows = [
        "Vendor: Paper Works",
        "Invoice Ref: A-1",
        "Date: 2026-08-19",
        "Currency: USD",
        *table,
        *extra,
    ]
    return offline(
        parse([Evidence(ID=str(n), Page=1, Text=row) for n, row in enumerate(rows)]), Policy.read()
    )


def result(doc):
    return reconcile(doc, Policy.read(), uuid4(), "test.pdf", datetime.now(UTC))


@pytest.mark.parametrize("name", ["Notes pad", "Terms binder", "Note cards"])
def test_payable_before_prose(name):
    row = f"{name} 2 5.00"
    r = result(read(row))
    assert len(r.InvoiceLineItems) == 2
    assert r.InvoiceLineItems[1].Description == name
    assert r.InvoiceLineItems[1].Evidence[0].Text == row
    assert r.InvoicePreTaxTotals == "20.00"
    assert r.InvoiceTaxTotals is r.InvoicePostTaxTotals is None
    assert r.Status == "NEEDS_REVIEW"


@pytest.mark.parametrize(
    "text",
    [
        "Note: Prices include tax",
        "Prices INCLUDE VAT",
        "VAT-inclusive prices",
        "Notes: Discount of 2.00 applies to this invoice",
        "Discount: $2.00",
        "Shipping 5",
        "Shipping: USD 5.00",
        "Freight charge 3",
        "Note: CREDIT MEMO",
        "Credit-note",
    ],
)
def test_unsupported_evidence_survives_correction(text):
    doc = read("Subtotal 10.00", text)
    edit = Review(
        expected_version=1,
        reason="Verify purchasing record",
        changes=[Change(field="PurchaseOrder", value="X9")],
    )
    for facts in (doc, correct(doc, edit, Policy.read())):
        r = result(facts)
        assert r.Status == "NEEDS_REVIEW"
        assert any(e.Text == text for e in r.Fields.values())
        assert any(issue.startswith("unsupported_") for issue in r.Issues)


def test_notes_and_line_discount_are_supported():
    r = result(
        read(
            "Terms: Net 30",
            "Note: Shipping labels available",
            table=("Product Qty Price Discount", "Shipping cartons 2 5.00 1.00"),
        )
    )
    assert r.Status == "COMPLETED" and r.InvoicePostTaxTotals == "9.45"
    assert len(r.SpecialNotes) == 2


def test_incomplete_row_never_contributes_zero():
    r = result(read("Pens 2"))
    line = r.InvoiceLineItems[1]
    assert line.Description == "Pens" and line.Evidence[0].Text == "Pens 2"
    assert line.UnitPrice is line.LinePreTax is None
    assert r.InvoicePreTaxTotals is r.InvoiceTaxTotals is r.InvoicePostTaxTotals is None
    assert r.Status == "NEEDS_REVIEW" and r.InvoiceLineItems[0].LinePreTax == "10.00"


@pytest.mark.parametrize("text", ["Notes pad 2", "Terms binder 2", "Note cards 2"])
def test_incomplete_row_with_note_prefix(text):
    r = result(read(text))
    assert r.Status == "NEEDS_REVIEW"
    assert r.InvoicePreTaxTotals is r.InvoiceTaxTotals is r.InvoicePostTaxTotals is None
    line = r.InvoiceLineItems[1]
    assert line.Evidence[0].Text == text and line.UnitPrice is None


@pytest.mark.parametrize("text", ["Terms Net 30", "Notes: deliver by 5", "Terms: Net 30"])
def test_numbered_prose_after_table(text):
    r = result(read(text))
    assert r.Status == "COMPLETED" and r.InvoicePostTaxTotals == "10.50"
    assert r.SpecialNotes[0].Text == text


@pytest.mark.parametrize(
    ("boundary", "candidate", "page"),
    [
        (["Terms: Net 30"], "Notes pad 2 5.00", 1),
        (["Subtotal 10.00"], "Note cards 2 5.00", 1),
        (["Terms: Due by 2026-10-18", "Deliver to the west dock"], "Folders\t3   7", 2),
        (["Subtotal 10.00", "Page 2"], "Sleeves 1,5 2,50", 2),
    ],
)
def test_payable_evidence_survives_a_closed_table(boundary, candidate, page):
    original = read(*boundary)
    # Reparse with the raw candidate on its original page, without a new header.
    rows = [
        "Supplier: Paper Works",
        "Invoice Ref: R-1",
        "Date: 2026-08-19",
        "Currency: USD",
        "Product Qty Price",
        "Notebooks 1 10.00",
        *boundary,
    ]
    evidence = [Evidence(ID=str(i), Page=1, Text=text) for i, text in enumerate(rows)]
    evidence.append(Evidence(ID="candidate", Page=page, Text=candidate))
    facts = offline(parse(evidence), Policy.read())
    edit = Review(
        expected_version=1,
        reason="Checked order number",
        changes=[Change(field="PurchaseOrder", value="X9")],
    )
    for doc in (facts, correct(facts, edit, Policy.read())):
        r = result(doc)
        assert "unallocated_payable_row" in r.Issues
        assert r.Status == "NEEDS_REVIEW"
        assert r.InvoicePreTaxTotals is r.InvoiceTaxTotals is r.InvoicePostTaxTotals is None
        assert evidence[-1] in r.Fields.values()
        assert r.Printed == original.Printed
        assert all(note.Text != candidate for note in r.SpecialNotes)


@pytest.mark.parametrize(
    ("heading", "first", "late"),
    [
        ("Qty Price Product", "1 10.00 Notebooks", "2 5 Notes pad"),
        ("Qty Product Price", "1 Notebooks 10.00", "2 Notes pad 5"),
        ("SKU Qty Product Price", "B4 1 Notebooks 10.00", "C2 2 Notes pad 5"),
    ],
)
def test_closed_table_uses_the_previous_column_order_to_detect_payable_evidence(
    heading, first, late
):
    r = result(read("Subtotal 10.00", late, table=(heading, first)))
    assert r.Status == "NEEDS_REVIEW"
    assert r.Issues == ["unallocated_payable_row"]
    assert r.Printed["subtotal"] == "10.00"
    assert r.InvoicePreTaxTotals is r.InvoiceTaxTotals is r.InvoicePostTaxTotals is None
    assert any(ev.Text == late for ev in r.Fields.values())


@pytest.mark.parametrize(
    "text",
    [
        "Note: 20% discount applies to this invoice",
        "Notes: 12,5 % INVOICE DISCOUNT",
        "Terms: Discount (7.5 %) on the balance",
        "Discount at 4 percent on the invoice",
        "A 5 % year-end discount applies to the order",
    ],
)
def test_document_percentage_discount_survives_an_unrelated_edit(text):
    facts = read("Subtotal 10.00", text)
    edit = Review(
        expected_version=1,
        reason="Checked order number",
        changes=[Change(field="PurchaseOrder", value="X9")],
    )
    for doc in (facts, correct(facts, edit, Policy.read())):
        r = result(doc)
        assert r.Status == "NEEDS_REVIEW"
        assert "unsupported_invoice_discount" in r.Issues
        assert any(ev.Text == text for ev in r.Fields.values())


def test_numbered_delivery_prose_and_explicit_line_discounts_complete():
    r = result(
        read(
            "Terms: Deliver 2026-10-18. Net 30",
            "Note: Deliver to building 2 room 15",
            "Notes: See discount schedule in the product catalog",
            table=("Product Qty Price Discount", "Notebooks 2 5.00 1.00"),
        )
    )
    assert r.Status == "COMPLETED" and r.InvoicePostTaxTotals == "9.45"
    assert len(r.SpecialNotes) == 3


@pytest.mark.parametrize(
    ("first", "second", "key"),
    [("Total 10.50", "Amount due 10.49", "total"), ("Tax 0.50", "VAT 1.50", "tax")],
)
def test_conflicting_printed_evidence(first, second, key):
    r = result(read(first, second, first))
    assert r.Status == "NEEDS_REVIEW" and key not in r.Deltas and key not in r.Printed
    assert {first, second} <= {ev.Text for ev in r.Fields.values()}
    agreeing = result(read(first, first))
    assert agreeing.Status == "COMPLETED" and agreeing.Deltas[key] == "+0.00"


def test_expense_summary_has_the_same_safeguards():
    from invoice_engine.adapters.expense import normalize

    def value(label, amount, page):
        return {
            "Type": {"Text": "TOTAL"},
            "PageNumber": page,
            "LabelDetection": {"Text": label},
            "ValueDetection": {"Text": amount, "Confidence": 99},
        }

    doc = normalize(
        [
            {
                "JobStatus": "SUCCEEDED",
                "ExpenseDocuments": [
                    {
                        "SummaryFields": [
                            value("Total", "10.50", 1),
                            value("Amount due", "10.49", 2),
                        ],
                        "Blocks": [
                            {
                                "BlockType": "LINE",
                                "Text": "Note: Prices include tax",
                                "Page": 2,
                                "Confidence": 99,
                            }
                        ],
                    }
                ],
            }
        ]
    )
    assert "total" not in doc.Printed
    assert "unsupported_inclusive_tax" in doc.Issues
    assert [(e.Text, e.Page) for e in doc.Fields.values()] == [
        ("Total 10.50", 1),
        ("Amount due 10.49", 2),
        ("Note: Prices include tax", 2),
    ]
