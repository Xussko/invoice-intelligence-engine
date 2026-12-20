"""Each transaction owns a short-lived connection. Never hold it during extraction."""

import json
import re
import sqlite3
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

from invoice_engine.domain.catalog import Policy
from invoice_engine.domain.contracts import Completion, Invoice, Result
from invoice_engine.domain.money import reconcile

ACTIVE = ("EXTRACTING", "CLASSIFYING", "VALIDATING")


class Conflict(Exception):
    """An existing request, result or lease prevents the write."""


def now():
    return datetime.now(UTC).isoformat()


def log(db, jid, kind, **details):
    db.execute(
        "INSERT INTO events(job,created,kind,payload) VALUES(?,?,?,?)",
        (jid, now(), kind, json.dumps(details)),
    )


class Store:
    def __init__(self, root: Path, clock=time.time):
        self.root = root
        self.clock = clock
        self.files = root / "sources"
        self.files.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self.tx() as db:
            if db.execute("PRAGMA user_version").fetchone()[0] == 0:
                db.executescript(Path(__file__).with_name("001.sql").read_text())

    @contextmanager
    def tx(self, write=True):
        db = sqlite3.connect(self.root / "jobs.sqlite", timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        finally:
            db.close()

    def submit(
        self,
        owner: str,
        name: str,
        data: bytes,
        policy: Policy,
        key: str | None = None,
        mode="offline",
    ) -> str:
        digest = sha256(data).hexdigest()
        jid = str(uuid4())
        safe = re.sub(r"[^\w .-]", "_", re.split(r"[\\/]", name)[-1])[:120] or "document"
        with self.tx() as db:
            existing = db.execute(
                "SELECT * FROM jobs WHERE owner=? AND request_key=?", (owner, key)
            ).fetchone()
            if existing:
                if (
                    existing["digest"],
                    existing["policy"],
                    existing["catalog"],
                    existing["mode"],
                ) != (digest, policy.raw, policy.version, mode):
                    raise Conflict("Request key already used with different content or options")
                return existing["id"]
            prior = db.execute(
                "SELECT id FROM jobs WHERE owner=? AND digest=? ORDER BY created DESC LIMIT 1",
                (owner, digest),
            ).fetchone()
            tmp = self.files / (jid + ".part")
            tmp.write_bytes(data)
            tmp.replace(self.files / jid)
            db.execute(
                """INSERT INTO jobs(id,owner,name,digest,policy,catalog,mode,created,updated,status,request_key,duplicate)
                VALUES(?,?,?,?,?,?,?,?,?,'QUEUED',?,?)""",
                (
                    jid,
                    owner,
                    safe,
                    digest,
                    policy.raw,
                    policy.version,
                    mode,
                    now(),
                    now(),
                    key,
                    prior[0] if prior else None,
                ),
            )
            log(db, jid, "QUEUED", mode=mode)
        return jid

    def get(self, owner: str, jid: str):
        with self.tx(False) as db:
            row = db.execute("SELECT * FROM jobs WHERE owner=? AND id=?", (owner, jid)).fetchone()
            if not row:
                raise KeyError(jid)
            return dict(row)

    def result(self, owner: str, jid: str, version: int | None = None) -> Result:
        job = self.get(owner, jid)
        with self.tx(False) as db:
            row = db.execute(
                "SELECT result FROM revisions WHERE job=? AND version=?",
                (jid, job["version"] if version is None else version),
            ).fetchone()
            if not row:
                raise Conflict("No such result version")
            return Result.model_validate_json(row[0])

    def claim(self, jid=None):
        with self.tx() as db:
            job = db.execute(
                """SELECT * FROM jobs WHERE (? IS NULL OR id=?)
               AND status IN ('QUEUED','RETRY_PENDING','EXTRACTING','CLASSIFYING','VALIDATING')
               AND expiry<=? ORDER BY created LIMIT 1""",
                (jid, jid, self.clock()),
            ).fetchone()
            if not job:
                return None
            token = uuid4().hex
            db.execute(
                "UPDATE jobs SET lease=?,expiry=?,attempt=attempt+1,status='EXTRACTING',updated=? WHERE id=?",
                (token, self.clock() + 180, now(), job["id"]),
            )
            log(db, job["id"], "EXTRACTING", attempt=job["attempt"] + 1)
            return dict(db.execute("SELECT * FROM jobs WHERE id=?", (job["id"],)).fetchone())

    def fence(self, db, job):
        current = db.execute("SELECT * FROM jobs WHERE id=?", (job["id"],)).fetchone()
        if (
            not current
            or current["lease"] != job["lease"]
            or current["attempt"] != job["attempt"]
            or current["expiry"] <= self.clock()
            or current["version"] != job["version"]
            or current["status"] != job["status"]
        ):
            raise Conflict("Worker lease expired")

    def move(self, job, status, error=None):
        with self.tx() as db:
            self.fence(db, job)
            if status not in ("FAILED", "RETRY_PENDING") and (job["status"], status) not in [
                ("EXTRACTING", "CLASSIFYING"),
                ("CLASSIFYING", "VALIDATING"),
            ]:
                raise Conflict("Illegal stage transition")
            db.execute(
                "UPDATE jobs SET status=?,updated=?,error=? WHERE id=?",
                (status, now(), error, job["id"]),
            )
            log(db, job["id"], status, error=error)
            job["status"] = status

    def calls(self, job):
        with self.tx(False) as db:
            return [
                json.loads(r[0])
                for r in db.execute(
                    "SELECT payload FROM events WHERE job=? AND kind='MODEL_CALL' ORDER BY seq",
                    (job["id"],),
                )
            ]

    def meter(self, job, call):
        with self.tx() as db:
            self.fence(db, job)
            log(db, job["id"], "MODEL_CALL", attempt=job["attempt"], **call)

    def publish(self, job, doc: Invoice, usage=None):
        with self.tx() as db:
            self.fence(db, job)
            if job["status"] != "VALIDATING":
                raise Conflict("Validation required")
            business = None
            if doc.Vendor and doc.InvoiceID and doc.Currency:
                business = json.dumps(
                    [
                        " ".join(v.casefold().split())
                        for v in [doc.Vendor, doc.InvoiceID, doc.Currency]
                    ]
                )
            prior = db.execute(
                "SELECT * FROM jobs WHERE owner=? AND business=? AND id<>? ORDER BY created DESC LIMIT 1",
                (job["owner"], business, job["id"]),
            ).fetchone()
            if job["duplicate"] or prior:
                code = "duplicate_content"
                if not job["duplicate"]:
                    job["duplicate"] = prior["id"]
                    old = Invoice.model_validate_json(prior["facts"])
                    code = (
                        "conflicting_revision"
                        if (
                            old.Printed != doc.Printed
                            or [(i.Quantity, i.UnitPrice, i.Discount) for i in old.Items]
                            != [(i.Quantity, i.UnitPrice, i.Discount) for i in doc.Items]
                        )
                        else "duplicate_reference"
                    )
                doc = doc.model_copy(update={"Issues": [*doc.Issues, code]})
            db.execute(
                "UPDATE jobs SET business=?,duplicate=?,usage=? WHERE id=?",
                (business, job["duplicate"], json.dumps(usage), job["id"]),
            )
            return self.record(db, job, doc, usage)

    def record(self, db, job, doc, usage):
        jid = job["id"]
        version = job["version"] + 1
        policy = Policy.parse(job["policy"], job["catalog"])
        result = reconcile(doc, policy, UUID(jid), job["name"], datetime.now(UTC), version, usage)
        db.execute(
            "INSERT INTO revisions VALUES(?,?,?,?)",
            (jid, version, result.model_dump_json(), doc.model_dump_json()),
        )
        db.execute(
            "UPDATE jobs SET version=?,status=?,facts=?,updated=?,lease=NULL,expiry=0,error=NULL WHERE id=?",
            (version, result.Status, doc.model_dump_json(), now(), jid),
        )
        log(db, jid, result.Status, version=version, issues=result.Issues)
        if result.Status == "COMPLETED":
            event = Completion(
                event_id=uuid4(),
                job_id=UUID(jid),
                version=version,
                scope=job["owner"],
                timestamp=datetime.now(UTC),
                result_ref=f"/v1/invoices/{jid}/result?version={version}",
            )
            db.execute(
                "INSERT INTO completions VALUES(?,?,?,?)",
                (jid, version, str(event.event_id), event.model_dump_json()),
            )
        return result
