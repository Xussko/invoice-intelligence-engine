"""Deadline for parsing untrusted files. Run as a disposable child process."""

import subprocess
import sys

from pydantic import TypeAdapter

from invoice_engine.domain.contracts import Evidence

from .document import InvalidDocument, extract

ROWS = TypeAdapter(list[Evidence])


def isolated(data: bytes) -> list[Evidence]:
    try:
        child = subprocess.run(
            [sys.executable, "-m", "invoice_engine.adapters.sandbox"],
            input=data,
            capture_output=True,
            timeout=90,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise InvalidDocument("Document exceeded processing limit") from exc
    if child.returncode == 2:
        raise InvalidDocument("Invalid document")
    if child.returncode:
        raise RuntimeError("Parser unavailable")
    return ROWS.validate_json(child.stdout)


if __name__ == "__main__":
    if sys.platform == "linux":
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (75, 80))
        resource.setrlimit(resource.RLIMIT_AS, (1536 * 1024**2,) * 2)
    try:
        sys.stdout.buffer.write(ROWS.dump_json(extract(sys.stdin.buffer.read())))
    except InvalidDocument:
        sys.exit(2)
