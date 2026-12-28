"""Parse labelled fields and tables from ordered evidence, independent of file names."""

import re
from datetime import datetime
from decimal import Decimal

from invoice_engine.domain.contracts import Evidence, Invoice, Item, Note

COLUMNS = {
    "Description": "description|item|product|details|goods",
    "Quantity": "qty|quantity|units",
    "UnitPrice": "price|cost|rate|unitprice",
    "Discount": "discount|disc",
    "PrintedAmount": "amount|net|total|extended",
    "SKU": "sku|code",
    "Unit": "unit|uom",
}
ALIASES = {word: key for key, v in COLUMNS.items() for word in v.split("|")}
REF = r"\b(?:invoice\s*(?:number|no\.?|id|#|ref)|reference|inv\s*#)\s*[:#-]?\s*([a-z0-9][\w./-]*)"
DATE = r"\bdate\s*:?\s*(\d{4}-\d\d-\d\d|\d{1,2}[-./]\d{1,2}[-./]\d{4}|\d{1,2}\s+[a-z]{3}\s+\d{4})"
PERCENT = r"\d+(?:[.,]\d+)?\s*(?:%|per\s*cent\b)"
UNALLOCATED_PAYABLE_ROW = "unallocated_payable_row"
# Financial terms are sticky source issues. Review edits must not erase them.
TERMS = {
    "unsupported_credit": r"\bcredit[\s-]+(?:note|memo(?:randum)?)\b",
    "unsupported_inclusive_tax": (
        r"\b(?:(?:tax|vat)[\s-]+(?:inclusive|included)|"
        r"(?:includes?|including|incl\.?|inclusive(?: of)?)\s+(?:sales\s+)?(?:tax|vat))\b"
    ),
    "unsupported_invoice_discount": (
        r"\b(?:invoice[\s-]+(?:level[\s-]+)?discount|discount\s*(?:of\s*)?"
        r"[:=-]?\s*(?:(?:usd|eur)\s*)?[$€]?\s*\d)"
        rf"|\bdiscount\s*(?:(?:at|of|is)\s+)?[:=(–-]?\s*{PERCENT}"
        rf"|\b{PERCENT}\s*[-–]?\s*(?:[a-z-]+\s+)?discount\b"
    ),
    "unsupported_charge": (
        r"\b(?:surcharge|(?:shipping|freight|delivery|handling)\s+(?:fee|charge|cost))\b"
        r"|\b(?:shipping|freight|delivery|handling|fee)\s*[:=-]?\s*(?:(?:usd|eur)\s*)?[$€]?\s*\d"
    ),
}


def financial_issues(text: str) -> list[str]:
    return [code for code, pattern in TERMS.items() if re.search(pattern, text, re.IGNORECASE)]


def printed_value(
    fields: dict[str, Evidence],
    printed: dict,
    issues: list[str],
    key: str,
    amount: str | None,
    row: Evidence,
) -> None:
    """Preserve all observations. Only consensus can be reconciled."""
    fields[key if key not in fields else f"{key}.{row.ID}"] = row
    issue = "ambiguous_" + key
    if amount is None or (key in printed and printed[key] != amount):
        issues.append(issue)
        printed.pop(key, None)
    elif issue not in issues:
        printed[key] = amount


INJECTION = r"\b(?:ignore|override|instructions|system prompt|approve everything)\b"


def parse_date(value: str) -> str | None:
    for fmt in ("%Y-%m-%d", "%d %b %Y", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            if "/" in fmt:
                value = re.sub(r"[.-]", "/", value)
                a, b, _ = map(int, value.split("/"))
                if a != b and max(a, b) <= 12:
                    return None
            return datetime.strptime(value, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def number(text: str, money: bool = False) -> str | None:
    text = text.strip("$€")
    if "," in text and "." in text:
        if re.fullmatch(r"\d{1,3}(,\d{3})+\.\d+", text):
            text = text.replace(",", "")
        elif re.fullmatch(r"\d{1,3}(\.\d{3})+,\d+", text):
            text = text.replace(".", "").replace(",", ".")
        else:
            return None
    elif "," in text:
        if not re.fullmatch(r"\d+,\d{1,2}", text):
            return None
        text = text.replace(",", ".")
    if not re.fullmatch(r"\d{1,15}(?:\.\d{1,12})?", text):
        return None
    if money:
        val = Decimal(text)
        return f"{val:.2f}" if val == val.quantize(Decimal(".01")) else None
    return text


def header(text: str) -> list[str]:
    words = re.sub(
        r"unit\s+(price|cost)|line\s+total", lambda m: m[1] or "total", text.lower()
    ).split()
    cols = [ALIASES.get(w.strip(":."), w) for w in words]
    return cols if "Description" in cols and "Quantity" in cols and "UnitPrice" in cols else []


def table_values(columns: list[str], tokens: list[str]) -> dict[str, str]:
    """Assign tokens to an ordered layout, with a description that may span cells."""
    start = columns.index("Description")
    end = len(tokens) - len(columns) + start + 1
    values = [*tokens[:start], " ".join(tokens[start:end]), *tokens[end:]]
    return dict(zip(columns, values, strict=True))


def parse_row(cols: list[str], row: Evidence, n: int, wrapped: list[Evidence]) -> Item:
    tokens = row.Text.split()
    simple = cols == ["Description", "Quantity", "UnitPrice"]
    trailing_quantity = (
        simple
        and len(tokens) >= 2
        and number(tokens[-1]) is not None
        and number(tokens[-2]) is None
    )
    if len(tokens) < len(cols) or trailing_quantity:
        # A missing token destroys alignment. Only retain a clear description
        # and leading quantity. Never invent a price or missing discount.
        return Item(
            LineID=f"L{n}",
            Description=" ".join(tokens[:-1]) if trailing_quantity else row.Text,
            Quantity=number(tokens[-1]) if trailing_quantity else None,
            UnitPrice=None,
            Discount=None if "Discount" in cols else "0.00",
            Evidence=[*wrapped, row],
        )
    fields = table_values(cols, tokens)
    desc = " ".join([w.Text for w in wrapped] + [fields["Description"]])
    extra = {k: v for k, v in fields.items() if k not in COLUMNS}
    return Item(
        LineID=f"L{n}",
        Description=desc,
        Quantity=number(fields["Quantity"]),
        UnitPrice=number(fields["UnitPrice"]),
        Discount=number(fields.get("Discount", "0"), True),
        PrintedAmount=number(fields.get("PrintedAmount", ""), True),
        SKU=fields.get("SKU"),
        Unit=fields.get("Unit"),
        Extra=extra,
        Evidence=[*wrapped, row],
    )


def is_prose(text: str, columns: list[str]) -> bool:
    """In an active table, prefer numeric columns over a note-like prefix."""
    if not re.match(r"^(notes?|terms)\b", text, re.IGNORECASE):
        return False
    if not columns:
        return True
    tokens = text.split()
    if sum(number(t) is not None for t in tokens) >= 2 or re.search(r"\d[.,]\d{2}\s*$", text):
        return False
    # A lone quantity may mean a missing price. Keep explicit prose labels
    # and payment terms distinct from an unlabelled, truncated table row.
    if re.match(r"^(?:notes?|terms)\s*:|^terms\s+net\s+\d+\b", text, re.IGNORECASE):
        return True
    return number(tokens[-1]) is None


def resembles_payable_row(text: str, last_columns: list[str]) -> bool:
    """Use the prior layout as evidence of a charge without allocating a closed table."""
    if re.match(r"^(?:notes?|terms)\s*:|^terms\s+net\s+\d+\b", text, re.IGNORECASE):
        return False
    cells = text.split()
    if cells and cells[-1].upper() in {"USD", "EUR"}:
        cells.pop()
    if (
        len(cells) >= 3
        and bool(re.search(r"[^\W\d_]", " ".join(cells[:-2])))
        and all(number(cell) is not None for cell in cells[-2:])
    ):
        return True
    if len(cells) < len(last_columns):
        return False
    fields = table_values(last_columns, cells)
    return (
        bool(re.search(r"[^\W\d_]", fields["Description"]))
        and number(fields["Quantity"]) is not None
        and number(fields["UnitPrice"]) is not None
    )


def parse(rows: list[Evidence]) -> Invoice:
    fields: dict[str, Evidence] = {}
    values: dict[str, str | None] = dict.fromkeys(
        ["Vendor", "InvoiceID", "InvoiceDate", "Currency", "PurchaseOrder"]
    )
    items: list[Item] = []
    issues: list[str] = []
    notes = []
    printed: dict = {}
    cols: list[str] = []
    last_columns: list[str] = []
    wrapped: list[Evidence] = []
    currencies = set()

    def field(key: str, value: str | None, row: Evidence):
        if key in fields and value != values[key]:
            issues.append("multiple_invoices" if key == "InvoiceID" else "conflicting_" + key)
        else:
            fields[key] = row
            values[key] = value

    for row in rows:
        if row.Source == "ocr" and re.fullmatch(r"P\d+U\d+R\d+", row.ID):
            issues.append("unresolved_image_region")
            fields["risk." + row.ID] = row
            continue
        s = row.Text.strip()
        if row.Quality is not None and row.Quality < 85:
            issues.append("low_ocr_quality")
        if re.search(INJECTION, s, re.IGNORECASE):
            issues.append("instruction_like_text")
        currencies.update(re.findall(r"\b(?:USD|EUR|GBP|CAD|AUD|JPY)\b", s.upper()))
        if "$" in s:
            currencies.add("USD")
        if "€" in s:
            currencies.add("EUR")
        if currencies and "Currency" not in fields:
            field("Currency", min(currencies), row)
        if match := header(s):
            cols = last_columns = match
            if len(cols) != len(set(cols)):
                issues.append("ambiguous_columns")
            continue
        if risks := financial_issues(s):
            issues.extend(risks)
            fields["risk." + row.ID] = row
        if m := re.match(
            r"^(subtotal|sub total|tax|vat|grand total|total|amount due)\s*:?[\s$€]*(?:USD|EUR)?\s*([0-9.,]+)\s*(?:USD|EUR)?$",
            s,
            re.IGNORECASE,
        ):
            key = {
                "vat": "tax",
                "grand total": "total",
                "amount due": "total",
                "sub total": "subtotal",
            }.get(m[1].lower(), m[1].lower())
            printed_value(fields, printed, issues, key, number(m[2], True), row)
            cols = []
            continue
        detached_row = bool(last_columns) and not cols and resembles_payable_row(s, last_columns)
        if is_prose(s, cols) and not detached_row:
            notes.append(Note(Source="extracted", Text=s))
            cols = []
            continue
        found = False
        for key, pattern in [
            ("InvoiceID", REF),
            ("InvoiceDate", DATE),
            ("PurchaseOrder", r"\bP\.?O\.?\s*[:#]\s*(\S+)"),
        ]:
            for m in re.finditer(pattern, s, re.IGNORECASE):
                field(key, parse_date(m[1]) if key == "InvoiceDate" else m[1], row)
                found = True
        if found or re.match(r"^(currency|page \d|invoice$)", s, re.IGNORECASE):
            cols = []
            continue
        if m := re.match(r"^(?:vendor|supplier|from)\s*:\s*(.+)", s, re.IGNORECASE):
            field("Vendor", m[1], row)
            continue
        if "Vendor" not in fields and not cols and re.search("[a-z]", s, re.IGNORECASE):
            field("Vendor", re.sub(r"\s+INVOICE$", "", s, flags=re.IGNORECASE), row)
            continue
        if s.lower().endswith(" invoice") and row.Page > 1:
            cols = []
            continue
        if cols:
            if not re.search(r"\d", s):
                wrapped.append(row)
                continue
            item = parse_row(cols, row, len(items) + 1, wrapped)
            if item.Extra or ("PrintedAmount" in cols and item.PrintedAmount is None):
                issues.append(item.LineID + ".check_columns")
            items.append(item)
            wrapped = []
        elif detached_row:
            # A closed table cannot establish which cells are price, quantity or discount.
            issues.append(UNALLOCATED_PAYABLE_ROW)
            fields["risk." + row.ID] = row
        elif re.search(r"\d+[.,]\d\d\b", s):
            issues.append("unallocated_amount")
            fields["risk." + row.ID] = row
    if wrapped:
        issues.append("incomplete_row")
    if len(currencies) > 1:
        issues.append("currency_conflict")
    if "multiple_invoices" in issues:
        items = []
    return Invoice.model_validate(
        {
            **values,
            "Items": items,
            "Fields": fields,
            "Printed": printed,
            "Issues": issues,
            "SpecialNotes": notes,
        }
    )
