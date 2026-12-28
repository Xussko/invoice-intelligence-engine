"""Run the durable offline queue independently of the HTTP server."""

import json
import os
import time
from pathlib import Path

from invoice_engine.adapters.local import Store
from invoice_engine.application.worker import work
from invoice_engine.domain.duplicates import Conflict


def main():
    store = Store(Path(os.getenv("INVOICE_HOME", "work/local")))
    while True:
        try:
            if not work(store):
                time.sleep(0.4)
        except Conflict:
            print(json.dumps({"outcome": "lease_lost"}), flush=True)
        except Exception as exc:  # noqa: BLE001 - isolate jobs in the polling loop
            print(json.dumps({"outcome": "failed", "error_kind": type(exc).__name__}), flush=True)
            time.sleep(1)


if __name__ == "__main__":
    main()
