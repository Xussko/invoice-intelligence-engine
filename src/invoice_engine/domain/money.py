"""Compute from facts afresh for both automated and reviewed revisions."""

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, localcontext
from uuid import UUID

from .catalog import Policy
from .contracts import Invoice, Item, Line, Result

CENT = Decimal("0.01")


def rounded(amount: Decimal) -> Decimal:
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def calculate(item: Item, policy: Policy, issues: list[str]) -> Line:
    def flag(reason: str):
        issues.append(f"{item.LineID}.{reason}")

    rate = None if item.TaxCategory is None else policy.lookup(item.TaxCategory).rate
    net = tax = gross = None
    if not item.Description.strip() or not item.Evidence:
        flag("missing_evidence")
    if rate is None:
        flag("category_required")
    if item.Quantity is None or item.UnitPrice is None or item.Discount is None:
        flag("missing_amount")
    else:
        quantity = Decimal(item.Quantity)
        amount = quantity * Decimal(item.UnitPrice) - Decimal(item.Discount)
        if amount < 0 or quantity == 0:
            flag("unsupported_amount")
        else:
            net = rounded(amount)
            if rate is not None:
                tax = rounded(net * Decimal(rate))
                gross = net + tax
    return Line(
        **item.model_dump(),
        LinePreTax=str(net) if net is not None else None,
        TaxRate=rate,
        TaxAmount=str(tax) if tax is not None else None,
        LinePostTax=str(gross) if gross is not None else None,
    )


def reconcile(
    invoice: Invoice,
    policy: Policy,
    job_id: UUID,
    name: str,
    when: datetime,
    version: int = 1,
    usage: tuple[int | None, int | None] | None = None,
) -> Result:
    issues = list(invoice.Issues)
    for field in ("Vendor", "InvoiceID"):
        if not (getattr(invoice, field) or "").strip():
            issues.append("missing_" + field)
    try:
        date.fromisoformat(invoice.InvoiceDate or "")
    except ValueError:
        issues.append("date_required")
    supported = invoice.Currency in ("USD", "EUR")
    if not supported:
        issues.append("currency_required")
    if not invoice.Items:
        issues.append("no_lines")
    if len({i.LineID for i in invoice.Items}) != len(invoice.Items):
        raise ValueError("Duplicate line ID")
    with localcontext() as ctx:
        ctx.prec = 80
        lines = [calculate(i, policy, issues) for i in invoice.Items]

        def total(values: list[str | None]) -> str | None:
            if (
                not supported
                or {
                    "unallocated_payable_row",
                    "unresolved_image_region",
                    "unresolved_expense_evidence",
                    "ambiguous_expense_group",
                }.intersection(issues)
                or not values
                or None in values
            ):
                return None
            return str(sum((Decimal(v) for v in values if v is not None), Decimal("0.00")))

        totals = {
            "subtotal": total([i.LinePreTax for i in lines]),
            "tax": total([i.TaxAmount for i in lines]),
            "total": total([i.LinePostTax for i in lines]),
        }
        deltas = {}

        def compare(key: str, actual: str | None, printed: str | None):
            if actual is not None and printed is not None:
                diff = Decimal(actual) - Decimal(printed)
                deltas[key] = f"{diff:+.2f}"
                if diff:
                    issues.append(key + ".mismatch")

        for key, value in invoice.Printed.items():
            compare(key, totals[key], value)
        for line in lines:
            compare(line.LineID, line.LinePreTax, line.PrintedAmount)
    prompt, completion = usage if usage is not None else (0, 0)
    return Result(
        **invoice.model_dump(exclude={"Items", "Issues"}),
        JobID=job_id,
        FileName=name,
        ProcessingDateTime=when,
        AIPromptTokens=prompt,
        AICompletionTokens=completion,
        InvoicePreTaxTotals=totals["subtotal"],
        InvoiceTaxTotals=totals["tax"],
        InvoicePostTaxTotals=totals["total"],
        InvoiceLineItems=lines,
        Deltas=deltas,
        CatalogVersion=policy.version,
        CatalogDigest=policy.digest,
        Mode="offline" if usage is None else "bedrock",
        ResultVersion=version,
        Issues=list(dict.fromkeys(issues)),
        Status="NEEDS_REVIEW" if issues else "COMPLETED",
        usage_status="not_used" if usage is None else "incomplete" if None in usage else "complete",
    )
