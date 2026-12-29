"""DynamoDB compare-and-swap publishes small manifests over unique S3 objects."""

import json
import re
import time
from hashlib import sha256
from uuid import uuid4

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError

from invoice_engine.application.review import correct
from invoice_engine.domain.catalog import Policy
from invoice_engine.domain.contracts import Completion, Invoice, Result, ResultSummary
from invoice_engine.domain.duplicates import Conflict, identity, pending_copy, reviewed, revision

from .bedrock import PROMPT_VERSION, update_attempt
from .document import MAX_FILE
from .local import now


def pack(row):
    return {k: TypeSerializer().serialize(v) for k, v in row.items()}


def unpack(row):
    return {k: TypeDeserializer().deserialize(v) for k, v in row.items()}


def digest(value):
    return sha256(value.encode()).hexdigest()


class Cloud:
    def __init__(self, db, s3, table, bucket):
        self.db, self.s3, self.table, self.bucket = db, s3, table, bucket

    def blob(self, path, data=None):
        if data is not None:
            self.s3.put_object(Bucket=self.bucket, Key=path, Body=data)
            return path
        stream = self.s3.get_object(Bucket=self.bucket, Key=path)["Body"]
        try:
            if path.startswith("source/"):
                return stream.read(MAX_FILE + 1)
            return stream.read()
        finally:
            stream.close()

    def read(self, pk, sk="META"):
        row = self.db.get_item(
            TableName=self.table, Key=pack({"pk": pk, "sk": sk}), ConsistentRead=True
        )
        return unpack(row.get("Item", {}))

    def insert(self, row):
        return {
            "Put": {
                "TableName": self.table,
                "Item": pack(row),
                "ConditionExpression": "attribute_not_exists(pk)",
            }
        }

    def save(self, job, stage, *, delay=None, extra=(), details=None, initial=False):
        # Every state mutation advances the generation. A stale worker cannot publish.
        previous = int(job.get("generation", 0))
        row: dict = dict(job, status=stage, updated=now(), generation=previous + 1)
        row["scope_status"] = row["owner"] + "#" + stage
        actions = list(extra)
        if delay is not None:
            row.update(due=int(time.time()) + delay, pending="work")
            if delay == 0:
                actions.append(
                    self.insert(
                        {
                            "pk": row["pk"],
                            "sk": f"OUT#{previous + 1}",
                            "kind": "dispatch",
                            "generation": previous + 1,
                            "id": row["id"],
                        }
                    )
                )
        else:
            row.pop("pending", None)
            row.pop("due", None)
        write = self.insert(row)
        if not initial:
            write["Put"].update(
                ConditionExpression="generation = :v",
                ExpressionAttributeValues=pack({":v": previous}),
            )
        actions.extend(
            [
                write,
                self.insert(
                    {
                        "pk": row["pk"],
                        "sk": f"EV#{previous + 1:09}",
                        "kind": stage,
                        "time": row["updated"],
                        "details": details or {},
                    }
                ),
            ]
        )
        try:
            self.db.transact_write_items(TransactItems=actions)
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "TransactionCanceledException" and any(
                r.get("Code") == "ConditionalCheckFailed"
                for r in exc.response.get("CancellationReasons", [])
            ):
                raise Conflict("Version changed. Reload before retry.") from exc
            raise
        job.clear()
        job.update(row)

    def meter(self, job, call):
        current = self.read(job["pk"])
        if (
            current.get("owner") != job["owner"]
            or current.get("generation") != job["generation"]
            or current.get("status") != "CLASSIFYING"
            or current.get("due", 0) <= time.time()
        ):
            raise Conflict("Classification lease expired")
        ledger = list(current.get("ledger", []))
        entry = dict(call, attempt=int(job["attempt"]))
        if update_attempt(ledger, entry):
            # Only update the invocation snapshot after the generation-checked
            # write succeeds, including when a reservation fails before send.
            candidate = dict(job, ledger=ledger)
            self.save(candidate, "CLASSIFYING", delay=150, details=entry)
            job.update(candidate)

    def submit(self, owner, name, data, policy, key=None, mode="bedrock"):
        if len(policy.raw) > 60000:
            raise ValueError("Policy too large")
        content = sha256(data).hexdigest()
        fingerprint = digest(content + policy.version + policy.digest + mode)
        claim = "K#" + digest(owner + "\0" + (key or uuid4().hex))
        duplicate = "D#" + digest(owner + "\0" + content)
        jid = str(uuid4())
        for attempt in range(3):
            existing = self.read(claim)
            if existing:
                if existing["fingerprint"] != fingerprint:
                    raise Conflict("Request key conflict")
                return existing["id"]
            linked = self.read(duplicate)
            if not attempt:
                self.blob("source/" + jid, data)
            stamp = now()
            job = {
                "pk": "J#" + jid,
                "sk": "META",
                "id": jid,
                "owner": owner,
                "created": stamp,
                "sort": stamp + "#" + jid,
                "mode": mode,
                "prompt": PROMPT_VERSION,
                "extraction_version": "textract-expense-v1",
                "digest": content,
                "policy": policy.raw.decode(),
                "catalog": policy.version,
                "name": re.sub(r"[^\w .-]", "_", re.split(r"[\\/]", name)[-1])[:120],
                "version": 0,
                "attempt": 0,
                "error": None,
                "duplicate": linked.get("id"),
                "cycle": 0,
            }
            extra = [
                self.insert({"pk": claim, "sk": "META", "fingerprint": fingerprint, "id": jid})
            ]
            if not linked:
                extra.append(self.insert({"pk": duplicate, "sk": "META", "id": jid}))
            try:
                self.save(job, "QUEUED", delay=0, extra=extra, initial=True)
                return jid
            except Conflict:
                if attempt == 2:
                    raise
        raise Conflict("Concurrent upload")

    def get(self, owner, jid):
        row = self.read("J#" + jid)
        if row.get("owner") != owner:
            raise KeyError(jid)
        row["policy"] = row["policy"].encode()
        return row

    def source(self, owner, jid):
        return self.blob("source/" + self.get(owner, jid)["id"])

    def result(self, owner, jid, version=None):
        row = self.get(owner, jid)
        pointer = self.read(row["pk"], "V#" + str(version or row["version"]))
        if not pointer:
            raise Conflict("Result unavailable")
        return Result.model_validate_json(self.blob(pointer["result"]))

    def history(self, owner, status, limit, cursor):
        field = "scope_status" if status else "owner"
        values = {":id": owner + "#" + status if status else owner}
        cond = "#k=:id"
        if cursor:
            cond += " AND #s<:before"
            values[":before"] = "#".join(cursor)
        response = self.db.query(
            TableName=self.table,
            IndexName=field,
            KeyConditionExpression=cond,
            ExpressionAttributeNames={"#k": field, "#s": "sort"} if cursor else {"#k": field},
            ExpressionAttributeValues=pack(values),
            ScanIndexForward=False,
            Limit=limit,
        )
        rows = []
        for item in response["Items"]:
            jid = unpack(item)["id"]
            try:
                row = self.get(owner, jid)
            except KeyError:
                continue
            if status and row["status"] != status:
                continue
            if row["version"] and "summary" not in row:
                result = self.result(owner, jid, row["version"])
                row["summary"] = ResultSummary.from_result(result).model_dump()
            rows.append(row)
        last_key = response.get("LastEvaluatedKey")
        return rows, unpack(last_key)["sort"].split("#", 1) if last_key else None

    def timeline(self, owner, jid, cursor, limit):
        job = self.get(owner, jid)
        response = self.db.query(
            TableName=self.table,
            KeyConditionExpression="pk=:pk AND sk BETWEEN :a AND :b",
            ExpressionAttributeValues=pack(
                {":pk": job["pk"], ":a": f"EV#{cursor + 1:09}", ":b": "EV#~"}
            ),
            Limit=limit,
            ConsistentRead=True,
        )
        rows = [unpack(r) for r in response["Items"]]
        return {
            "items": [{k: r[k] for k in ("time", "kind", "details")} for r in rows],
            "cursor": int(rows[-1]["sk"][3:])
            if rows and response.get("LastEvaluatedKey")
            else None,
        }

    def match(self, job, doc, extra):
        """Fence the business claim and its comparison revision in the publication transaction."""
        owner, jid = job["owner"], job["id"]
        first = self.read("D#" + digest(owner + "\0" + job["digest"]))["id"]
        exact = first if pending_copy(job, first, doc) else None
        peer_version = None
        if first != jid:
            # Even a pending original can publish while the copy is in flight.
            # Fence the observation on which routing to business matching rests.
            original = self.get(owner, first)
            if not original["version"]:
                exact = first
            if exact:
                # Published versions cannot return to zero. Once released, the
                # original may itself be the reference peer. DynamoDB forbids
                # checking the same item twice in one transaction.
                self.fence_peer(original, extra)
                peer_version = int(original["version"])
        key = identity(doc)
        business = None
        if key and not exact:
            # Preserve the original currency spelling of existing index keys.
            business = "B#" + digest(json.dumps([owner, key[0], key[1], key[2].upper()]))
        previous = job.get("business")
        if "business" not in job and job.get("facts"):
            # Pre-index-metadata revisions stored the claim only in B#.
            old = Invoice.model_validate_json(self.blob(job["facts"]))
            if old.Vendor and old.InvoiceID and old.Currency:
                legacy = "B#" + digest(
                    json.dumps(
                        [owner, old.Vendor.casefold(), old.InvoiceID.casefold(), old.Currency]
                    )
                )
                if self.read(legacy).get("id") == jid:
                    previous = legacy
        if previous and previous != business:
            extra.append(
                {
                    "Delete": {
                        "TableName": self.table,
                        "Key": pack({"pk": previous, "sk": "META"}),
                        "ConditionExpression": "#id = :id",
                        "ExpressionAttributeNames": {"#id": "id"},
                        "ExpressionAttributeValues": pack({":id": jid}),
                    }
                }
            )
        prior = None
        claim = None
        if business:
            linked = self.read(business)
            if not linked:
                extra.append(self.insert({"pk": business, "sk": "META", "id": jid}))
                claim = business
            elif linked["id"] == jid:
                claim = business
            else:
                # Check ownership as well as peer generation. A missing claim
                # is already fenced by the conditional insert above.
                extra.append(
                    {
                        "ConditionCheck": {
                            "TableName": self.table,
                            "Key": pack({"pk": business, "sk": "META"}),
                            "ConditionExpression": "#id = :id",
                            "ExpressionAttributeNames": {"#id": "id"},
                            "ExpressionAttributeValues": pack({":id": linked["id"]}),
                        }
                    }
                )
                peer = self.get(owner, linked["id"])
                # A peer may have moved between the index and metadata reads.
                if "business" in peer and peer["business"] != business:
                    raise Conflict("Invoice reference changed. Reload before retry.")
                prior = self.result(owner, peer["id"], peer["version"])
                self.fence_peer(peer, extra)
        return exact, prior, claim, peer_version

    def fence_peer(self, peer, extra):
        extra.append(
            {
                "ConditionCheck": {
                    "TableName": self.table,
                    "Key": pack({"pk": peer["pk"], "sk": "META"}),
                    "ConditionExpression": "generation = :v",
                    "ExpressionAttributeValues": pack({":v": peer["generation"]}),
                }
            }
        )

    def publish(self, job, doc, usage, edit=None, preview=False, *, decision=None):
        if not edit and job["version"]:
            raise Conflict("Already published")
        policy = Policy.parse(job["policy"].encode(), job["catalog"])
        extra: list[dict] = []
        exact, prior, claim, peer_version = self.match(job, doc, extra)
        doc, result, target = revision(
            job, doc, policy, usage, exact, prior, edit.acknowledge if edit else []
        )
        v = result.ResultVersion
        if edit:
            result = reviewed(
                job, edit, doc, result, target, peer_version, prior, preview, decision
            )
            if preview:
                return result
        prefix = f"results/{job['id']}/{v}/{uuid4().hex}"
        ref = self.blob(prefix + ".json", result.model_dump_json().encode())
        facts = self.blob(prefix + ".facts", doc.model_dump_json().encode())
        extra.append(
            self.insert({"pk": job["pk"], "sk": "V#" + str(v), "result": ref, "facts": facts})
        )
        if result.Status == "COMPLETED":
            event = Completion(
                event_id=uuid4(),
                scope=job["owner"],
                version=v,
                job_id=result.JobID,
                timestamp=result.ProcessingDateTime,
                result_ref=f"/v1/invoices/{job['id']}/result?version={v}",
            )
            extra.append(
                self.insert(
                    {
                        "pk": job["pk"],
                        "sk": "DONE#" + str(v),
                        "event": event.model_dump(mode="json"),
                    }
                )
            )
        candidate = dict(
            job,
            version=v,
            facts=facts,
            usage=usage,
            error=None,
            business=claim,
            duplicate=target,
            summary=ResultSummary.from_result(result).model_dump(),
        )
        details = {"version": v, "issues": result.Issues, "duplicate": target}
        if edit:
            details.update(actor=job["owner"], **edit.model_dump())
        self.save(candidate, result.Status, extra=extra, details=details)
        job.clear()
        job.update(candidate)
        return result

    def review(self, owner, jid, edit, preview=False, *, decision=None):
        job = self.get(owner, jid)
        if job["status"] != "NEEDS_REVIEW" or job["version"] != edit.expected_version:
            raise Conflict("Stale version")
        policy = Policy.parse(job["policy"], job["catalog"])
        job["policy"] = policy.raw.decode()
        doc = correct(Invoice.model_validate_json(self.blob(job["facts"])), edit, policy)
        return self.publish(job, doc, job["usage"], edit, preview, decision=decision)

    def retry(self, owner, jid):
        job = self.get(owner, jid)
        if job["status"] == "QUEUED":
            return
        if job["status"] != "FAILED" or job["error"] == "invalid_document":
            raise Conflict("Retry unavailable")
        job.update(
            policy=job["policy"].decode(), cycle=int(job["cycle"]) + 1, error=None, attempt=0
        )
        job.pop("ocr", None)
        self.save(job, "QUEUED", delay=0, details={"actor": owner})
