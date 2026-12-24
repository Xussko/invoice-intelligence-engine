"""Shared rules for matching a candidate revision to an existing invoice."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from invoice_engine.domain.contracts import Invoice, Result

from .catalog import Policy
from .money import reconcile

DUPLICATES = frozenset({"duplicate_content", "duplicate_reference", "conflicting_revision"})


def identity(doc: Invoice) -> tuple[str, str, str] | None:
    def normalized(value: str | None) -> str:
        return " ".join((value or "").casefold().split())

    key = normalized(doc.Vendor), normalized(doc.InvoiceID), normalized(doc.Currency)
    return key if all(key) else None


def pending_copy(job, first: str, doc: Invoice) -> bool:
    """An explicit content decision releases the copy for business matching.

    On review, correct() removes only acknowledged issues from stored facts.
    A later revision must not resurrect a resolved content hold.
    """
    return first != job["id"] and (not job["version"] or "duplicate_content" in doc.Issues)


def financials(r: Result) -> tuple:
    """Compare exact amounts from each revision's pinned policy, including unknowns."""

    def decimal(value: str | None):
        return Decimal(value) if value is not None else None

    return (
        r.Printed,
        r.InvoicePreTaxTotals,
        r.InvoiceTaxTotals,
        r.InvoicePostTaxTotals,
        [
            (decimal(i.Quantity), decimal(i.UnitPrice), i.Discount, i.TaxAmount, i.LinePostTax)
            for i in r.InvoiceLineItems
        ],
    )


def revision(
    job,
    doc: Invoice,
    policy: Policy,
    usage,
    exact: str | None,
    prior: Result | None,
    acknowledged: list[str],
) -> tuple[Invoice, Result, str | None]:
    """Workers, previews and commits use the same match and the same pinned amounts.

    An acknowledgement only applies to a previously visible reason and link.
    A change of identity can remove the old match or require a new decision.
    """
    args = (policy, UUID(job["id"]), job["name"], datetime.now(UTC), int(job["version"]) + 1, usage)
    issues = [issue for issue in doc.Issues if issue not in DUPLICATES]
    clean = doc.model_copy(update={"Issues": issues})
    result = reconcile(clean, *args)
    target = exact
    code = None
    if exact:
        code = "duplicate_content"
    elif prior:
        target = str(prior.JobID)
        code = (
            "conflicting_revision"
            if financials(result) != financials(prior)
            else "duplicate_reference"
        )
    # A content decision can cover the same invoice with identical amounts.
    # A different reference target or a financial conflict needs its own decision.
    accepted = code in acknowledged or (
        code == "duplicate_reference" and "duplicate_content" in acknowledged
    )
    # A primary under review can still move its claim. Do not allow another
    # completion to be left without an active reference if that happens.
    settled = prior is not None and prior.Status == "COMPLETED"
    if code and (target != job["duplicate"] or not accepted or not settled):
        clean = clean.model_copy(update={"Issues": [*issues, code]})
        result = reconcile(clean, *args)
    return clean, result, target
