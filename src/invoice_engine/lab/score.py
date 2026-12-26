"""One-to-one matching on normalized descriptions. First unmatched occurrence wins."""

import re
from collections import Counter, defaultdict


def normalized(s):
    return re.sub(r"\W+", "", s.casefold())


def score(pairs):
    counts: Counter[str] = Counter()
    groups: dict[str, Counter[str]] = defaultdict(Counter)
    classes: dict[str, Counter[str]] = defaultdict(Counter)
    problems = []
    for truth, result in pairs:
        c = groups[truth["meta"]["variant"]]
        c["attempts"] += 1
        r = result or {}
        c["failed"] += int(not result)
        for key in ("Vendor", "InvoiceID", "Currency", "InvoiceDate"):
            c[key] += int(normalized(r.get(key) or "") == normalized(truth[key]))
        remaining = list(r.get("InvoiceLineItems", []))
        c["predicted"] += len(remaining)
        c["expected"] += len(truth["items"])
        correct = True
        for item in truth["items"]:
            match = next(
                (p for p in remaining if normalized(p["Description"]) == normalized(item["text"])),
                None,
            )
            expected = item["category"]
            if match:
                remaining.remove(match)
                c["matched"] += 1
            predicted = match["TaxCategory"] if match else None
            if expected:
                c["known"] += 1
                c["known_matched"] += int(bool(match))
                c["abstained"] += int(bool(match) and predicted is None)
                if expected == predicted:
                    classes[expected]["tp"] += 1
                    c["classified"] += 1
                else:
                    classes[expected]["fn"] += 1
            if predicted and predicted != expected:
                classes[predicted]["fp"] += 1
            if (
                not match
                or predicted != expected
                or match["Quantity"] != item["quantity"]
                or match["UnitPrice"] != item["price"]
            ):
                correct = False
        c["extra"] += len(remaining)
        for p in remaining:
            if p["TaxCategory"]:
                classes[p["TaxCategory"]]["fp"] += 1
        totals = [
            r.get(k) for k in ("InvoicePreTaxTotals", "InvoiceTaxTotals", "InvoicePostTaxTotals")
        ]
        c["exact"] += int(totals == truth["totals"])
        hold = r.get("Status") == "NEEDS_REVIEW"
        auto = r.get("Status") == "COMPLETED"
        c["review"] += int(hold)
        c["expected_holds"] += int(truth["hold"])
        c["caught"] += int(hold and truth["hold"])
        c["unnecessary"] += int(hold and not truth["hold"])
        c["missed"] += int(auto and truth["hold"])
        ok = (
            correct
            and not remaining
            and totals == truth["totals"]
            and not truth["hold"]
            and all(
                normalized(r.get(k) or "") == normalized(truth[k])
                for k in ("Vendor", "InvoiceID", "Currency", "InvoiceDate")
            )
        )
        c["auto_correct" if ok else "auto_wrong"] += int(auto)
        if not ok or hold:
            problems.append(
                {
                    "id": truth["meta"]["id"],
                    "status": r.get("Status", "failed"),
                    "issues": r.get("Issues", []),
                    "expected_totals": truth["totals"],
                    "variant": truth["meta"]["variant"],
                    "expected": truth["hold"],
                    "totals": totals,
                }
            )
    for values in groups.values():
        counts.update(values)

    def ratio(a, b):
        return round(a / b, 4) if b else None

    f1 = {k: ratio(2 * v["tp"], 2 * v["tp"] + v["fn"] + v["fp"]) for k, v in classes.items()}
    return {
        "counts": counts,
        "by_input": groups,
        "f1": f1,
        "macro_f1": ratio(sum(f1.values()), len(f1)),
        "precision": ratio(counts["matched"], counts["predicted"]),
        "recall": ratio(counts["matched"], counts["expected"]),
        "accuracy": ratio(counts["classified"], counts["known_matched"]),
        "end_to_end": ratio(counts["classified"], counts["known"]),
        "cases": problems,
    }
