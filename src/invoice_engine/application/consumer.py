"""Sample downstream sink. The receipt and projection commit together."""

import sqlite3
from contextlib import closing
from pathlib import Path

from invoice_engine.domain.contracts import Completion


def consume(path: Path, body: str) -> bool:
    """Return true only for the first delivery of a validated completion event."""
    event = Completion.model_validate_json(body)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS ready(
        event_id TEXT PRIMARY KEY, scope TEXT, job TEXT, version INTEGER, reference TEXT,
        UNIQUE(scope,job,version))""")
        return (
            db.execute(
                "INSERT OR IGNORE INTO ready VALUES(?,?,?,?,?)",
                (
                    str(event.event_id),
                    event.scope,
                    str(event.job_id),
                    event.version,
                    event.result_ref,
                ),
            ).rowcount
            == 1
        )
