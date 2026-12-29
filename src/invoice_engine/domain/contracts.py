"""Case-sensitive public schema. Boxes are top-left x, y, right, bottom fractions."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Money = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]*)\.[0-9]{2}$")]
Number = Annotated[str, Field(pattern=r"^[0-9]{1,15}(\.[0-9]{1,12})?$")]
Coord = Annotated[float, Field(ge=0, le=1)]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class Evidence(Record):
    Quality: float | None = None
    ID: str
    Page: int = Field(ge=1, le=10)
    Text: str = Field(min_length=1)
    Box: tuple[Coord, Coord, Coord, Coord] | None = None
    Source: Literal["native", "ocr", "textract", "review"] = "native"


class Note(Record):
    Source: Literal["extracted", "generated"]
    Text: str


class Item(Record):
    LineID: str
    Description: str
    Quantity: Number | None
    UnitPrice: Number | None
    Discount: Money | None = "0.00"
    SKU: str | None = None
    Unit: str | None = None
    PrintedAmount: Money | None = None
    Extra: dict[str, str] = {}
    TaxCategory: str | None = None
    Explanation: str = ""
    Evidence: list[Evidence]


class Line(Item):
    LinePreTax: Money | None
    TaxRate: Number | None
    TaxAmount: Money | None
    LinePostTax: Money | None


class Invoice(Record):
    Vendor: str | None
    InvoiceID: str | None
    InvoiceDate: str | None
    Currency: str | None
    PurchaseOrder: str | None = None
    Printed: dict[Literal["subtotal", "tax", "total"], Money] = {}
    Fields: dict[str, Evidence] = {}
    SpecialNotes: list[Note] = []
    Issues: list[str] = []
    Items: list[Item]


class Result(Record):
    SchemaVersion: Literal["1.0"] = "1.0"
    JobID: UUID
    InvoiceID: str | None
    FileName: str
    AIPromptTokens: int | None = Field(ge=0)
    AICompletionTokens: int | None = Field(ge=0)
    ProcessingDateTime: AwareDatetime
    InvoicePreTaxTotals: Money | None
    InvoicePostTaxTotals: Money | None
    InvoiceTaxTotals: Money | None
    InvoiceLineItems: list[Line]
    SpecialNotes: list[Note]
    Currency: str | None
    Vendor: str | None
    InvoiceDate: str | None
    PurchaseOrder: str | None
    Fields: dict[str, Evidence]
    Printed: dict[str, Money]
    Deltas: dict[str, Annotated[str, Field(pattern=r"^[+-][0-9]+\.[0-9]{2}$")]]
    CatalogVersion: str
    CatalogDigest: str = Field(pattern="^[a-f0-9]{64}$")
    Mode: Literal["offline", "bedrock"]
    Status: Literal["COMPLETED", "NEEDS_REVIEW"]
    ResultVersion: int = Field(ge=1)
    Issues: list[str]
    usage_status: Literal["not_used", "complete", "incomplete"]

    @model_validator(mode="after")
    def check_status(self):
        if (self.Status == "NEEDS_REVIEW") != bool(self.Issues):
            raise ValueError("Inconsistent review state")
        if not self.Issues and (not self.InvoiceLineItems or self.InvoicePostTaxTotals is None):
            raise ValueError("Incomplete approval")
        return self


class Completion(Record):
    type: Literal["invoice.completed.v1"] = "invoice.completed.v1"
    event_id: UUID
    job_id: UUID
    scope: str
    version: int = Field(ge=1)
    timestamp: AwareDatetime
    schema_version: Literal["1.0"] = "1.0"
    result_ref: str


class ResultSummary(Record):
    """Bounded display fields from one published revision."""

    Vendor: str | None = Field(max_length=2048)
    InvoiceID: str | None = Field(max_length=2048)
    Currency: str | None = Field(max_length=16)
    InvoicePostTaxTotals: Annotated[Money, Field(max_length=64)] | None
    Issues: list[Annotated[str, Field(max_length=256)]] = Field(max_length=1)

    @classmethod
    def from_result(cls, result: Result):
        return cls(
            Vendor=result.Vendor[:2048] if result.Vendor is not None else None,
            InvoiceID=result.InvoiceID[:2048] if result.InvoiceID is not None else None,
            Currency=result.Currency[:16] if result.Currency is not None else None,
            InvoicePostTaxTotals=result.InvoicePostTaxTotals
            if result.InvoicePostTaxTotals is not None and len(result.InvoicePostTaxTotals) <= 64
            else None,
            Issues=[result.Issues[0][:256]] if result.Issues else [],
        )
