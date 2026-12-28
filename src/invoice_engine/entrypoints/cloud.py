"""HTTP adapter, durable dispatch and bounded asynchronous expense workflow."""

import io
import json
import os
import random
import time
from hashlib import sha256
from uuid import UUID

import boto3
import pypdfium2 as pdf
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from mangum import Mangum
from PIL import Image

from invoice_engine.adapters.bedrock import (
    PROMPT_VERSION,
    ProviderError,
    classify,
    configured,
    totals,
)
from invoice_engine.adapters.cloud import Cloud, pack, unpack
from invoice_engine.adapters.expense import normalize, pages
from invoice_engine.domain.catalog import Policy
from invoice_engine.domain.contracts import Invoice
from invoice_engine.domain.duplicates import Conflict

from .api import app_for


def client(name):
    return boto3.client(
        name, config=Config(connect_timeout=3, read_timeout=10, retries={"total_max_attempts": 2})
    )


def backend():
    return Cloud(client("dynamodb"), client("s3"), os.environ["TABLE"], os.environ["BUCKET"])


def http(event, context):
    return Mangum(app_for(backend(), origin=os.environ["ORIGIN"]), lifespan="off")(event, context)


def dispatch(event, context):
    queue = client("sqs")
    if "Records" in event:
        rows = [
            unpack(r["dynamodb"]["NewImage"])
            for r in event["Records"]
            if r["eventName"] == "INSERT"
        ]
        rows = [r for r in rows if r.get("kind") == "dispatch"]
    else:
        store = backend()
        response = store.db.query(
            TableName=store.table,
            IndexName="pending",
            KeyConditionExpression="#pending=:p AND #due<=:d",
            ExpressionAttributeNames={"#pending": "pending", "#due": "due"},
            ExpressionAttributeValues=pack({":p": "work", ":d": int(time.time())}),
            Limit=25,
        )
        rows = [unpack(r) for r in response["Items"]]
    for row in rows:
        queue.send_message(
            QueueUrl=os.environ["QUEUE"],
            MessageBody=json.dumps({"id": row["id"], "generation": int(row["generation"])}),
        )


def valid(data):
    if data.startswith(b"%PDF-"):
        with pdf.PdfDocument(data) as doc:
            if not 1 <= len(doc) <= 10:
                return False
            sizes = [doc[i].get_size() for i in range(len(doc))]
            return (
                max(max(s) for s in sizes) <= 3200
                and sum(w * h * 6.25 for w, h in sizes) <= 50000000
            )
    with Image.open(io.BytesIO(data), formats=["JPEG", "PNG"]) as image:
        if max(image.size) > 8000 or image.width * image.height > 16000000:
            return False
        image.verify()
    return True


def fail(store, job, error):
    job["error"] = error
    store.save(job, "FAILED", details={"error": error, "attempt": int(job["attempt"])})


def advance(store, job, textract, model_factory=configured):
    """A generation is a single-use fencing token. A due index repairs missing deliveries."""
    jid = job["id"]
    if not job.get("extracted"):
        if not job.get("ocr"):
            try:
                if not valid(store.blob("source/" + jid)):
                    return fail(store, job, "invalid_document")
            except (pdf.PdfiumError, ValueError, OSError, Image.DecompressionBombError):
                return fail(store, job, "invalid_document")
            token = sha256(f"{jid}-{job['cycle']}".encode()).hexdigest()
            response = textract.start_expense_analysis(
                DocumentLocation={"S3Object": {"Bucket": store.bucket, "Name": "source/" + jid}},
                ClientRequestToken=token,
                JobTag=jid,
                NotificationChannel={
                    "RoleArn": os.environ["TEXTRACT_ROLE"],
                    "SNSTopicArn": os.environ["TOPIC"],
                },
            )
            job.update(ocr=response["JobId"], polls=0, attempt=0)
            store.save(job, "EXTRACTING", delay=120)
            return
        results = list(pages(textract, job["ocr"]))
        state = results[0]["JobStatus"]
        if state == "IN_PROGRESS":
            job["polls"] += 1
            if job["polls"] > 5:
                return fail(store, job, "ocr_timeout")
            job["attempt"] = 0
            store.save(job, "EXTRACTING", delay=120)
            return
        if state not in ("SUCCEEDED", "PARTIAL_SUCCESS"):
            return fail(store, job, "ocr_failed")
        doc = normalize(results)
        path = f"results/{jid}/ocr-{job['generation']}"
        store.blob(path + ".raw", json.dumps(results).encode())
        job["pages"] = max(
            (r.get("DocumentMetadata", {}).get("Pages", 0) for r in results), default=0
        )
        job["extracted"] = store.blob(path, doc.model_dump_json().encode())
        job["attempt"] = 0
        store.save(job, "CLASSIFYING", delay=0)
        return
    doc = Invoice.model_validate_json(store.blob(job["extracted"]))
    policy = Policy.parse(job["policy"].encode(), job["catalog"])
    ledger = list(job.get("ledger", []))

    def meter(call):
        call["attempt"] = int(job["attempt"])
        job.setdefault("ledger", []).append(call)
        store.save(job, "CLASSIFYING", delay=150, details=call)

    if not job.get("classified"):
        if job.get("prompt") != PROMPT_VERSION:
            return fail(store, job, "prompt_version_unavailable")
        runtime, model_id, region = model_factory()
        if any((call["model"], call["region"]) != (model_id, region) for call in ledger):
            return fail(store, job, "model_version_unavailable")
        doc = classify(doc, policy, runtime, model_id, region, ledger, meter)
        job["classified"] = store.blob(
            f"results/{jid}/decision-{job['generation']}", doc.model_dump_json().encode()
        )
        store.save(job, "VALIDATING", delay=150)
    else:
        doc = Invoice.model_validate_json(store.blob(job["classified"]))
    store.publish(job, doc, totals(ledger))


def process(store, message, textract, model_factory=configured):
    callback = "JobTag" in message
    jid = message.get("JobTag") if callback else message.get("id")
    if not isinstance(jid, str):
        raise TypeError("Missing job")
    UUID(jid)
    job = store.read("J#" + jid)
    if not job or not job.get("pending"):
        return
    if callback:
        if not job.get("ocr"):
            raise RuntimeError("Early notification")
        if message.get("JobId") != job["ocr"] or job.get("extracted") or job.get("running"):
            return
    elif message.get("generation") != job["generation"] or job["due"] > time.time():
        return
    if job["attempt"] >= 3:
        return fail(store, job, "attempts_exhausted")
    started = time.monotonic()
    calls_before = len(job.get("ledger", []))
    attempt = int(job["attempt"]) + 1
    job["attempt"] = attempt
    job["error"] = None
    job["running"] = True
    try:
        store.save(job, "CLASSIFYING" if job.get("extracted") else "EXTRACTING", delay=150)
        job["running"] = False
        advance(store, job, textract, model_factory)
    except Conflict:
        # A winning generation or the scheduled due query will handle recovery.
        return
    except (ClientError, BotoCoreError, ProviderError):
        job["running"] = False
        if job["attempt"] >= 3:
            fail(store, job, "provider_unavailable")
        else:
            job["error"] = "provider_unavailable"
            store.save(job, "RETRY_PENDING", delay=random.randint(10, 45))
    finally:
        # Report only this delivery's usage, so callbacks do not inflate billing estimates.
        calls = job.get("ledger", [])[calls_before:]
        metrics = {
            "DurationMs": round(1000 * (time.monotonic() - started)),
            "Calls": len(calls),
            "Reviews": int(job["status"] == "NEEDS_REVIEW"),
            "Failures": int(job["status"] == "FAILED"),
            "Completions": int(job["status"] == "COMPLETED"),
            "Retries": int(job["status"] == "RETRY_PENDING"),
            "OcrPages": int(job.get("pages", 0))
            if job["status"] == "CLASSIFYING" and not calls
            else 0,
        }
        if calls:
            for name, value in zip(("InputTokens", "OutputTokens"), totals(calls), strict=True):
                if value is not None:
                    metrics[name] = value
        print(
            json.dumps(
                {
                    "_aws": {
                        "Timestamp": int(time.time() * 1000),
                        "CloudWatchMetrics": [
                            {
                                "Namespace": "Ledgerleaf",
                                "Dimensions": [["mode"]],
                                "Metrics": [{"Name": key} for key in metrics],
                            }
                        ],
                    },
                    **metrics,
                    "job_id": jid,
                    "correlation_id": jid,
                    "attempt": attempt,
                    "stage": job["status"],
                    "error_code": job.get("error"),
                    "mode": "bedrock",
                }
            )
        )


def worker(event, context):
    for record in event["Records"]:
        process(backend(), json.loads(record["body"]), client("textract"))
