import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import jsonschema
import pytest
from hypothesis import given
from hypothesis import strategies as st

from invoice_engine.domain.catalog import DEFAULT, Policy
from invoice_engine.domain.contracts import Evidence, Invoice, Item, Result
from invoice_engine.domain.money import reconcile

POLICY = Policy.read()


def row(i, qty, price, cat="STATIONERY", discount="0.00"):
    return Item(
        LineID=f"L{i}",
        Description="goods",
        Quantity=qty,
        UnitPrice=price,
        Discount=discount,
        TaxCategory=cat,
        Evidence=[Evidence(ID=str(i), Page=1, Text="goods")],
    )


def invoice(*items, **kw):
    return Invoice(
        Vendor="Harbour",
        InvoiceID="R1",
        InvoiceDate="2025-01-05",
        Currency="USD",
        Items=list(items),
        **kw,
    )


def run(doc):
    return reconcile(doc, POLICY, uuid4(), "paper.pdf", datetime.now(UTC))


def test_basket_and_reconciliation():
    items = [
        row(1, "2", "12.50"),
        row(2, "1", "80.00", "ELECTRONICS"),
        row(3, "3", "2.10", "FOOD_BASIC"),
    ]
    a = run(invoice(*items))
    assert [i.TaxAmount for i in a.InvoiceLineItems] == ["1.25", "14.40", "0.00"]
    assert (a.InvoicePreTaxTotals, a.InvoiceTaxTotals, a.InvoicePostTaxTotals) == (
        "111.30",
        "15.65",
        "126.95",
    )
    assert a.Status == "COMPLETED" and a.usage_status == "not_used"
    b = run(invoice(*items, Printed={"total": "126.94"}))
    assert b.Deltas == {"total": "+0.01"} and b.Status == "NEEDS_REVIEW"
    assert b.Printed["total"] == "126.94" and b.InvoicePostTaxTotals == "126.95"
    for obj in (a, b):
        jsonschema.validate(
            obj.model_dump(mode="json"), json.loads(Path("contracts/result.v1.json").read_text())
        )
        assert Result.model_validate_json(obj.model_dump_json()) == obj


def test_half_up_before_sum():
    r = run(invoice(row(1, "1", "0.10"), row(2, "1", "0.10")))
    assert r.InvoiceTaxTotals == "0.02" and r.InvoicePostTaxTotals == "0.22"


def test_fractional_discount():
    r = run(invoice(row(1, "1.5", "10.00", "ELECTRONICS", "2.00")))
    assert (r.InvoicePreTaxTotals, r.InvoiceTaxTotals, r.InvoicePostTaxTotals) == (
        "13.00",
        "2.34",
        "15.34",
    )


def test_unknown_and_correction():
    a = run(invoice(row(1, "1", "10.00", None)))
    assert a.InvoicePreTaxTotals == "10.00" and a.InvoiceTaxTotals is a.InvoicePostTaxTotals is None
    b = run(invoice(row(1, "1", "10.00")))
    assert b.InvoiceTaxTotals == "0.50" and b.InvoicePostTaxTotals == "10.50"
    with pytest.raises(ValueError):
        run(invoice(row(1, "1", "10", "OTHER")))
    assert run(invoice(row(1, None, "10"))).InvoicePreTaxTotals is None
    assert (
        run(invoice(row(1, "1", "10")).model_copy(update={"Currency": "JPY"})).InvoicePostTaxTotals
        is None
    )


@pytest.mark.parametrize("bad", [1.1, "NaN", "1e3", "Infinity", "1,000", "-2", "1.0000000000001"])
def test_reject_non_decimal_strings(bad):
    with pytest.raises(ValueError):
        row(1, bad, "10")


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("rate", "tax"),
        ("STATIONERY", "FOOD_BASIC"),
        ("FOOD_BASIC", "food"),
        ("Staple foods", " "),
        *(("0.05", x) for x in ["", "NaN", "-1", "1.01", "Inf"]),
    ],
)
def test_bad_policy(before, after):
    with pytest.raises(ValueError):
        Policy.parse(DEFAULT.read_bytes().replace(before.encode(), after.encode()), "v2")


@given(st.integers(1, 10000), st.integers(0, 100000))
def test_independent_integer_oracle(count, cents):
    a = run(invoice(row(1, str(count), str(Decimal(cents) / 100))))
    expected = count * cents + (count * cents * 5 + 50) // 100
    assert Decimal(a.InvoicePostTaxTotals) * 100 == expected
