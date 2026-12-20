"""One claim per invocation. IO runs outside of SQLite write transactions."""

from invoice_engine.adapters.document import InvalidDocument
from invoice_engine.adapters.local import Conflict, Store
from invoice_engine.adapters.sandbox import isolated
from invoice_engine.domain.catalog import Policy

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
        if job["mode"] != "offline":
            raise ValueError("Unsupported mode")
        doc = offline(doc, policy)
        store.move(job, "VALIDATING")
        return store.publish(job, doc)
    except Conflict:
        raise
    except InvalidDocument:
        store.move(job, "FAILED", "invalid_document")
    except Exception:
        store.move(job, "FAILED", "processing_error")
        raise
    return None
