"""Cold parser processes, one worker, no model calls. Keep all failures in the sample."""

import json
import platform
import subprocess
import tempfile
from datetime import UTC, datetime
from hashlib import sha256
from math import ceil
from pathlib import Path
from time import perf_counter

from invoice_engine.adapters.local import Store
from invoice_engine.application.worker import work
from invoice_engine.domain.catalog import Policy

from .generate import generate
from .score import score


def evaluate(split: str, out: Path, seed: int = 42):
    pairs = []
    durations = []
    failures = []
    policy = Policy.read()
    digest = sha256()
    pages = 0
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        generate(base / "docs", seed, split)
        store = Store(base / "db")
        for truth_path in sorted((base / "docs-truth").glob("*.json")):
            truth = json.loads(truth_path.read_text())
            data = (base / "docs" / truth_path.stem).read_bytes()
            digest.update(data)
            pages += 2 if truth["meta"]["variant"] == "mixed" else 1
            start = perf_counter()
            exported = None
            try:
                jid = store.submit("lab", truth_path.stem, data, policy)
                result = work(store, jid)
                if result:
                    exported = store.result("lab", jid).model_dump(mode="json")
                else:
                    failures.append(
                        {"id": truth["meta"]["id"], "error": store.get("lab", jid)["error"]}
                    )
            except Exception as exc:  # noqa: BLE001 - count every failed attempt
                failures.append({"id": truth["meta"]["id"], "error": type(exc).__name__})
            durations.append(round((perf_counter() - start) * 1000))
            pairs.append((truth, exported))
    durations.sort()
    report = score(pairs)
    ref = (
        subprocess.run(
            ["git", "rev-parse", "HEAD"], check=False, capture_output=True, text=True
        ).stdout.strip()
        if Path(".git").exists()
        else ""
    )
    report.update(
        mode="offline",
        split=split,
        seed=seed,
        commit=ref or None,
        utc=datetime.now(UTC).isoformat(),
        python=platform.python_version(),
        os=platform.system(),
        policy=policy.digest,
        version=policy.version,
        prompt=None,
        dataset=digest.hexdigest(),
        failures=failures,
        pages=pages,
        calls=0,
        tokens=0,
        provider_cost_usd="0.00",
        retries=0,
        p50_ms=durations[ceil(len(durations) * 0.5) - 1],
        p95_ms=durations[ceil(len(durations) * 0.95) - 1],
    )
    out.parent.mkdir(exist_ok=True, parents=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(report["counts"], indent=2))
    if report["counts"]["auto_wrong"] or failures:
        raise SystemExit(1)
