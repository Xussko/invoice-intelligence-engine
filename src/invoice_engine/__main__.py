"""Command-line entry point for isolated batch jobs."""

import argparse
import os
import time
from pathlib import Path

from invoice_engine.adapters.document import InvalidDocument, read
from invoice_engine.adapters.local import Store
from invoice_engine.application.worker import work
from invoice_engine.domain.catalog import DEFAULT, Policy


def finish(store: Store, jid: str):
    """A concurrent queue worker may already have won the claim."""
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        job = store.get("local", jid)
        if job["version"]:
            return store.result("local", jid)
        if job["status"] == "FAILED":
            raise InvalidDocument(f"Job {jid} failed ({job['error']})")
        if job["expiry"] <= store.clock() and (result := work(store, jid)):
            return result
        time.sleep(0.25)
    raise InvalidDocument(f"Job {jid} still pending. Retrieve it later.")


def main():
    parser = argparse.ArgumentParser(prog="python -m invoice_engine")
    commands = parser.add_subparsers(dest="command", required=True)
    gen = commands.add_parser("generate")
    gen.add_argument("--seed", type=int, default=42)
    gen.add_argument("--out", type=Path, required=True)
    process = commands.add_parser("process")
    process.add_argument("path", type=Path)
    process.add_argument("--mode", choices=["offline", "bedrock"], default="offline")
    process.add_argument("--catalog", type=Path, default=DEFAULT)
    process.add_argument("--out", type=Path)
    get = commands.add_parser("get")
    get.add_argument("job_id")
    evaluation = commands.add_parser("evaluate")
    evaluation.add_argument("--split", choices=["dev", "holdout"], required=True)
    evaluation.add_argument("--mode", choices=["offline"], default="offline")
    evaluation.add_argument("--out", type=Path, default=Path("work/evaluation.json"))
    args = parser.parse_args()
    if args.command == "evaluate":
        from .lab.evaluate import evaluate

        evaluate(args.split, args.out)
        return
    if args.command == "generate":
        from .lab.generate import generate

        generate(args.out, args.seed)
        return
    store = Store(Path(os.getenv("INVOICE_HOME", "work/local")))
    if args.command == "get":
        print(store.result("local", args.job_id).model_dump_json(indent=2))
        return
    if not args.path.exists():
        parser.error("Input does not exist")
    policy = Policy.read(args.catalog)
    paths = sorted(args.path.iterdir()) if args.path.is_dir() else [args.path]
    failed = False
    for path in paths:
        if not path.is_file():
            continue
        try:
            jid = store.submit("local", path.name, read(path), policy, mode=args.mode)
            result = finish(store, jid)
            body = result.model_dump_json(indent=2)
            if args.out:
                args.out.mkdir(exist_ok=True, parents=True)
                (args.out / (jid + ".json")).write_text(body, encoding="utf-8")
            print(body)
        except InvalidDocument as exc:
            print(str(exc))
            failed = True
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
