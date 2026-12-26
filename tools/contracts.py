"""Regenerate the versioned public contracts from application types."""

import json
from pathlib import Path

from invoice_engine.domain.contracts import Completion, Result


def write():
    from invoice_engine.entrypoints.api import app_for

    schema_api = app_for(None, local=True).openapi()
    Path("contracts/openapi.json").write_text(
        json.dumps(schema_api, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    Path("contracts").mkdir(exist_ok=True)
    models: list[tuple[str, type[Result | Completion]]] = [
        ("result", Result),
        ("completion", Completion),
    ]
    for name, model in models:
        schema = model.model_json_schema()
        schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
        if model is Result:
            schema["required"] = list(schema["properties"])
            schema["allOf"] = [
                {
                    "if": {"properties": {"Status": {"const": "COMPLETED"}}},
                    "then": {
                        "properties": {
                            "Issues": {"maxItems": 0},
                            "InvoiceLineItems": {"minItems": 1},
                            "Currency": {"enum": ["EUR", "USD"]},
                            **{
                                k: {"type": "string"}
                                for k in [
                                    "InvoiceTaxTotals",
                                    "InvoicePostTaxTotals",
                                    "InvoicePreTaxTotals",
                                    "Vendor",
                                    "InvoiceID",
                                    "InvoiceDate",
                                ]
                            },
                        }
                    },
                    "else": {"properties": {"Issues": {"minItems": 1}}},
                }
            ]
        Path(f"contracts/{name}.v1.json").write_text(
            json.dumps(schema, indent=2) + "\n", encoding="utf-8", newline="\n"
        )


if __name__ == "__main__":
    write()
