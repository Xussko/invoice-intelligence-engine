"""Fail CI on obvious credentials, local absolute paths and sensitive files."""

import re
import subprocess
from pathlib import Path

risk = re.compile(
    rb"(?i)(?:AKIA|ASIA)[A-Z0-9]{16}|gh[pousr]_[a-zA-Z0-9]{25}|github[_]pat_[a-z0-9_]{25}|-{5}BEGIN .{0,15}PRIVATE KEY-{5}|https?://[^/\s:]+:[^/\s]+@|[a-z]:[\\/]Users[\\/]|aws_secret_access_key\s*=\s*[a-z0-9+/]{20}"
    rb"|(?:xox[baprs]-|sk-proj-|glpat-)[a-z0-9_-]{20,}"
    rb"|authorization[\"' ]*[:=]\s*[\"']?bearer\s+[a-z0-9._-]{20,}"
    rb"|(?:token|api[_-]?key|password|client[_-]?secret)[\"' ]*[:=]\s*[\"'][a-z0-9+/=_-]{20,}[\"']"
)

PRIVATE_EXTENSIONS = {
    ".pem",
    ".db",
    ".sqlite",
    ".key",
    ".env",
    ".sqlite3",
    ".pfx",
    ".p12",
    ".jks",
    ".keystore",
    ".db3",
}


def sensitive(path: Path):
    name = path.name.lower()
    return (
        path.suffix.lower() in PRIVATE_EXTENSIONS
        or name in {".env", "credentials", ".netrc", "id_rsa", "id_ed25519", ".npmrc"}
        or (name.startswith(".env.") and name != ".env.example")
        or name.endswith((".sqlite-wal", ".sqlite-shm", ".sqlite3-wal", ".sqlite3-shm"))
    )


def main():
    for name in subprocess.check_output(["git", "ls-files", "-z"]).decode().split("\0"):
        if not name:
            continue
        path = Path(name)
        if path.is_symlink() or sensitive(path) or risk.search(path.read_bytes()):
            raise SystemExit("Check tracked file " + name)
    print("Tracked file scan passed")


if __name__ == "__main__":
    main()
