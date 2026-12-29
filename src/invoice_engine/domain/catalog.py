"""Load and pin the exact UTF-8 policy used by a job."""

import csv
import io
import re
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from types import MappingProxyType

DEFAULT = Path(__file__).with_name("demo-v1.csv")
HEADER = ["category_id", "label", "rate", "description", "examples", "exclusions"]


@dataclass(frozen=True)
class Category:
    category_id: str
    label: str
    rate: str
    description: str
    examples: str
    exclusions: str


@dataclass(frozen=True)
class Policy:
    version: str
    raw: bytes
    categories: Mapping[str, Category]

    @property
    def digest(self) -> str:
        return sha256(self.raw).hexdigest()

    def lookup(self, key: str) -> Category:
        if key not in self.categories:
            raise ValueError("Unknown category")
        return self.categories[key]

    @classmethod
    def parse(cls, raw: bytes, version: str) -> "Policy":
        rows = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        entries: dict[str, Category] = {}
        try:
            if next(rows, None) != HEADER:
                raise ValueError("Unexpected catalog columns")
            for row in rows:
                if len(row) != len(HEADER) or any(not cell.strip() for cell in row):
                    raise ValueError("Incomplete catalog entry")
                item = Category(*row)
                key = item.category_id
                if not re.fullmatch("[A-Z][A-Z0-9_]{0,63}", key) or key in entries:
                    raise ValueError("Invalid or duplicate category ID")
                if not re.fullmatch(r"[01](?:\.[0-9]{1,12})?", item.rate) or Decimal(item.rate) > 1:
                    raise ValueError("Invalid fractional rate")
                entries[key] = item
        except csv.Error as exc:
            raise ValueError("Invalid CSV") from exc
        if not entries or not version.strip():
            raise ValueError("Missing policy or version")
        return cls(version, raw, MappingProxyType(entries))

    @classmethod
    def read(cls, path: Path = DEFAULT) -> "Policy":
        return cls.parse(path.read_bytes(), path.stem)
