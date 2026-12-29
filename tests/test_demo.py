import subprocess
import sys

from invoice_engine.adapters.local import Store
from invoice_engine.application.worker import work


def test_unseen_layout_and_simulated_recovery(tmp_path, monkeypatch):
    monkeypatch.setenv("INVOICE_HOME", str(tmp_path))
    subprocess.run(
        [sys.executable, "tools/demo.py", "--out", str(tmp_path), "--simulate-failure"], check=True
    )
    store = Store(tmp_path)
    row = store.history("local", "FAILED", 1, None)[0][0]
    assert row["error"] == "simulated_outage"
    store.retry("local", row["id"])
    result = work(store, row["id"])
    assert result.Status == "COMPLETED" and result.InvoicePostTaxTotals == "378.00"
    assert len(result.InvoiceLineItems) == 36
    assert result.InvoiceLineItems[-1].Evidence[0].Page == 2
