"""Fail CI on obvious credentials, local absolute paths and sensitive files."""

import re
import subprocess
from pathlib import Path

risk = re.compile(
    rb"(?i)(?:AKIA|ASIA)[A-Z0-9]{16}|gh[pousr]_[a-zA-Z0-9]{25}|github[_]pat_[a-z0-9_]{25}|-{5}BEGIN .{0,15}PRIVATE KEY-{5}|https?://[^/\s:]+:[^/\s]+@|[a-z]:[\\/]Users[\\/]|aws_secret_access_key\s*=\s*[a-z0-9+/]{20}"
)
for name in subprocess.check_output(["git", "ls-files", "-z"]).decode().split("\0"):
    if name and (
        Path(name).suffix in (".pem", ".db", ".sqlite", ".key", ".env")
        or risk.search(Path(name).read_bytes())
    ):
        raise SystemExit("Check tracked file " + name)
print("Tracked file scan passed")
