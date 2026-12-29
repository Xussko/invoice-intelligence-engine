"""Use generated placeholders so the scanner never echoes a test value."""

from pathlib import Path
from runpy import run_path

import pytest

scanner = run_path("tools/scan.py")
risk = scanner["risk"]
sensitive = scanner["sensitive"]


@pytest.mark.parametrize(
    "name",
    [
        ".env",
        "nested/.env.stage",
        "db.sqlite-wal",
        "auth.p12",
        "vault.PFX",
        "demo.env",
        "id_ed25519",
        "credentials",
    ],
)
def test_private_names(name):
    assert sensitive(Path(name))
    assert not sensitive(Path(".env.example"))


def test_synthetic_patterns():
    for prefix in (
        b"gh" + b"p_",
        b"sk-" + b"proj-",
        b'client_secret = "',
        b"authorization: " + b"Bearer ",
        b"https://user:",
    ):
        assert (
            risk.search(prefix + b"x" * 40 + b'@example.invalid/"')
            if prefix.startswith(b"https")
            else risk.search(prefix + b"x" * 40 + b'"')
        )
