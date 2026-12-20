"""Apply bounded corrections to the previous facts, never to computed values."""

from typing import Literal

from pydantic import Field, model_validator

from invoice_engine.domain.catalog import Policy
from invoice_engine.domain.contracts import Invoice, Item, Record


class Change(Record):
    line_id: str | None = None
    field: Literal[
        "Vendor",
        "InvoiceID",
        "InvoiceDate",
        "Currency",
        "PurchaseOrder",
        "TaxCategory",
        "Description",
        "Quantity",
        "UnitPrice",
        "Discount",
    ]
    value: str = Field(min_length=1, max_length=180)


class Review(Record):
    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=500)
    changes: list[Change] = Field(max_length=40, default=[])
    acknowledge: list[str] = Field(max_length=10, default=[])

    @model_validator(mode="after")
    def valid(self):
        if len(self.reason.strip()) < 3 or not (self.changes or self.acknowledge):
            raise ValueError("A correction or acknowledgement and reason are required")
        if len({(c.line_id, c.field) for c in self.changes}) != len(self.changes):
            raise ValueError("Duplicate edit")
        return self


ACK = {
    "duplicate_content",
    "duplicate_reference",
    "conflicting_revision",
    "low_ocr_quality",
    "instruction_like_text",
    "invalid_decision",
    "model_input_review",
    "model_budget",
    "invalid_tool",
    "invalid_model_action",
}


def correct(doc: Invoice, edit: Review, policy: Policy) -> Invoice:
    values = doc.model_dump()
    lines = {i.LineID: i.model_dump() for i in doc.Items}
    if not set(edit.acknowledge) <= ACK.intersection(doc.Issues):
        raise ValueError("Issue requires corrected source")
    values["Issues"] = [i for i in doc.Issues if i not in edit.acknowledge]
    for change in edit.changes:
        field = change.field
        value = change.value.strip()
        if not value:
            raise ValueError("Blank edit")
        if field in ("Vendor", "InvoiceID", "InvoiceDate", "Currency", "PurchaseOrder"):
            if change.line_id is not None:
                raise ValueError("Header field only")
            values[field] = value
        else:
            if not change.line_id or change.line_id not in lines:
                raise ValueError("Unknown line")
            line = lines[change.line_id]
            if field == "TaxCategory":
                policy.lookup(value)
                line["Explanation"] = "Reviewer selection"
            line[field] = value
    for change in edit.changes:
        if change.field == "Description" and not any(
            c.field == "TaxCategory" and c.line_id == change.line_id for c in edit.changes
        ):
            raise ValueError("Reclassify edited description")
    values["Items"] = [Item.model_validate(v) for v in lines.values()]
    return Invoice.model_validate(values)
