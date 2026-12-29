"""One claim per invocation. IO runs outside of SQLite write transactions."""

from invoice_engine.adapters.bedrock import ProviderError, classify, compatible, configured, totals
from invoice_engine.adapters.document import InvalidDocument
from invoice_engine.adapters.local import Store
from invoice_engine.adapters.sandbox import isolated
from invoice_engine.domain.catalog import Policy
from invoice_engine.domain.duplicates import Conflict

from .classify import offline
from .parse import parse


def work(store: Store, jid: str | None = None):
    job = store.claim(jid)
    if job is None:
        return None
    try:
        doc = parse(isolated((store.files / job["id"]).read_bytes()))
        store.move(job, "CLASSIFYING")
        policy = Policy.parse(job["policy"], job["catalog"])
        usage = None
        if job["mode"] == "offline":
            doc = offline(doc, policy)
        else:
            client, model, region = configured()
            ledger = store.calls(job)
            if not compatible(ledger, model, region):
                store.move(job, "FAILED", "model_version_unavailable")
                return None
            doc = classify(
                doc, policy, client, model, region, ledger, lambda call: store.meter(job, call)
            )
            usage = totals(ledger)
        store.move(job, "VALIDATING")
        return store.publish(job, doc, usage)
    except ProviderError:
        store.move(job, "RETRY_PENDING" if job["attempt"] < 3 else "FAILED", "provider_unavailable")
    except Conflict:
        raise
    except InvalidDocument:
        store.move(job, "FAILED", "invalid_document")
    except Exception:
        store.move(job, "FAILED", "processing_error")
        raise
    return None
