"""Versioned API shared by explicit loopback development and authenticated cloud."""

import base64
import io
import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteError
from starlette.types import ASGIApp, Receive, Scope, Send

from invoice_engine.adapters.document import MAX_FILE, InvalidDocument, preview_image
from invoice_engine.adapters.local import Store
from invoice_engine.application.review import Review
from invoice_engine.domain.catalog import DEFAULT, Policy
from invoice_engine.domain.contracts import Result, ResultSummary
from invoice_engine.domain.duplicates import Conflict, Proposal

ROOT = "/v1/invoices"
JOB = ROOT + "/{job_id}"
Status = Literal[
    "QUEUED",
    "EXTRACTING",
    "CLASSIFYING",
    "VALIDATING",
    "RETRY_PENDING",
    "FAILED",
    "NEEDS_REVIEW",
    "COMPLETED",
]


class Accepted(BaseModel):
    job_id: str
    status: Status
    polling_url: str


class JobMetadata(BaseModel):
    job_id: str
    status: Status
    mode: str
    created: str
    updated: str
    attempt: int
    version: int
    name: str
    duplicate: str | None
    error: str | None
    retry_after: int | None
    can_retry: bool
    can_review: bool
    digest: str


class Job(JobMetadata):
    result: Result | None
    categories: list[dict]


class JobSummary(JobMetadata):
    result: ResultSummary | None


class History(BaseModel):
    items: list[JobSummary]
    cursor: str | None


def encode(value):
    return base64.urlsafe_b64encode(json.dumps(value).encode()).decode() if value else None


def decode(value):
    if not value:
        return None
    try:
        pair = json.loads(base64.b64decode(value, altchars=b"-_", validate=True))
        if (
            not isinstance(pair, list)
            or len(pair) != 2
            or not all(isinstance(x, str) for x in pair)
        ):
            raise ValueError
        return pair
    except ValueError as exc:
        raise HTTPException(400, "Invalid cursor") from exc


def kind(data):
    for prefix, mime in [
        (b"%PDF-", "application/pdf"),
        (b"\xff\xd8\xff", "image/jpeg"),
        (b"\x89PNG\r\n\x1a\n", "image/png"),
    ]:
        if data.startswith(prefix):
            return mime
    raise HTTPException(415, "Choose a PDF, PNG or JPEG")


class RequestBudget:
    """Bound actual body bytes, including chunked edits, before FastAPI parsing."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http" or scope["method"] != "POST":
            return await self.app(scope, receive, send)

        # Read only up to the request budget. Rejecting part way through multipart
        # parsing can otherwise leave spooled uploads for garbage collection.
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > MAX_FILE + 65536:
                response = JSONResponse(
                    {
                        "code": "too_large",
                        "message": "Request exceeds limit",
                        "correlation_id": scope["state"]["cid"],
                        "fields": [],
                    },
                    status_code=413,
                )
                return await response(scope, receive, send)
            body.extend(chunk)
            if not message.get("more_body"):
                break

        sent = False

        async def replay():
            nonlocal sent
            if not sent:
                sent = True
                payload = bytes(body)
                body.clear()
                return {"type": "http.request", "body": payload, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


def app_for(store, *, local=False, policy_path=DEFAULT, origin="http://127.0.0.1:3000"):
    app = FastAPI(
        title="Ledgerleaf", version="1.0", docs_url="/docs" if local else None, redoc_url=None
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[origin],
        allow_methods=["GET", "POST"],
        expose_headers=["X-Pages", "Review-Decision"],
        allow_headers=["Review-Decision", "Content-Type", "Idempotency-Key", "Authorization"],
    )

    app.add_middleware(RequestBudget)

    def error(request, status, message, fields=None):
        code = {
            400: "malformed",
            401: "unauthenticated",
            403: "forbidden",
            404: "not_found",
            409: "conflict",
            413: "too_large",
            415: "unsupported_type",
            422: "invalid_input",
            429: "throttled",
        }.get(status, "service_error")
        return JSONResponse(
            {
                "code": code,
                "message": message,
                "correlation_id": request.state.cid,
                "fields": fields or [],
            },
            status_code=status,
        )

    @app.middleware("http")
    async def boundary(request: Request, call_next):
        request.state.cid = str(uuid4())
        if local:
            if request.headers.get("origin") not in (
                None,
                origin,
                str(request.base_url).rstrip("/"),
            ) or request.url.hostname not in ("127.0.0.1", "localhost", "testserver"):
                return error(request, 403, "Use the local review site")
            request.state.owner = "local"
            request.state.groups = {"reviewer", "operator"}
        elif request.url.path != "/healthz" and request.method != "OPTIONS":
            claims = (
                request.scope.get("aws.event", {})
                .get("requestContext", {})
                .get("authorizer", {})
                .get("jwt", {})
                .get("claims", {})
            )
            if not claims.get("sub") or claims.get("token_use") != "access":
                return error(request, 401, "Access token required")
            request.state.owner = claims["sub"]
            request.state.groups = set(
                str(claims.get("cognito:groups", ""))
                .strip("[]")
                .replace(chr(34), "")
                .replace(",", " ")
                .replace("'", "")
                .split()
            )
        size = request.headers.get("content-length", "0")
        if not size.isdigit():
            return error(request, 400, "Invalid content length")
        if len(size) > 10 or int(size) > MAX_FILE + 65536:
            return error(request, 413, "Maximum file size is 3 MiB")
        if request.method == "POST" and request.url.path == ROOT:
            if not request.headers.get("content-type", "").startswith("multipart/form-data"):
                return error(request, 400, "Use a multipart file field")
            if not request.headers.get("content-length") or request.headers.get(
                "transfer-encoding"
            ):
                return error(request, 400, "Content length required")
        try:
            response = await call_next(request)
        except Exception as exc:  # noqa: BLE001 - sanitize uncaught framework errors
            print(
                json.dumps({"correlation": request.state.cid, "error_kind": type(exc).__name__}),
                flush=True,
            )
            return error(request, 500, "Service failure. Use the correlation ID for support.")
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Correlation-ID"] = request.state.cid
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(StarletteError)
    async def http_error(request, exc):
        return error(request, exc.status_code, exc.detail)

    @app.exception_handler(KeyError)
    async def missing(request, exc):
        return error(request, 404, "Invoice unavailable")

    @app.exception_handler(Conflict)
    async def conflict(request, exc):
        return error(request, 409, str(exc))

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return error(request, 422, "Check document or correction fields")

    @app.exception_handler(RequestValidationError)
    async def validation(request, exc):
        return error(
            request,
            422,
            "Check the highlighted fields",
            [{"field": ".".join(map(str, e["loc"])), "error": e["type"]} for e in exc.errors()],
        )

    def metadata(request, row):
        return JobMetadata(
            job_id=row["id"],
            can_retry=row["status"] == "FAILED"
            and row["error"] != "invalid_document"
            and "operator" in request.state.groups,
            can_review=row["status"] == "NEEDS_REVIEW" and "reviewer" in request.state.groups,
            retry_after=2 if row["status"] not in ("COMPLETED", "NEEDS_REVIEW", "FAILED") else None,
            **{
                k: row[k]
                for k in (
                    "status",
                    "mode",
                    "created",
                    "updated",
                    "attempt",
                    "version",
                    "name",
                    "duplicate",
                    "error",
                    "digest",
                )
            },
        )

    @app.get("/healthz")
    def health():
        return {"ok": True}

    @app.post(ROOT, status_code=202)
    def upload(
        request: Request,
        response: Response,
        file: UploadFile,
        idempotency_key: Annotated[str | None, Header(max_length=128, min_length=1)] = None,
    ) -> Accepted:
        data = file.file.read(MAX_FILE + 1)
        if len(data) > MAX_FILE:
            raise HTTPException(413, "Maximum file size is 3 MiB")
        kind(data)
        owner = request.state.owner
        jid = store.submit(
            owner,
            file.filename or "document",
            data,
            Policy.read(policy_path),
            idempotency_key,
            "offline" if local else "bedrock",
        )
        url = ROOT + "/" + jid
        response.headers["Location"] = url
        return Accepted(job_id=jid, status=store.get(owner, jid)["status"], polling_url=url)

    @app.get(ROOT)
    def history(
        request: Request,
        status: Status | None = None,
        limit: int = Query(20, ge=1, le=50),
        cursor: str | None = Query(None, max_length=1024),
    ) -> History:
        rows, next_key = store.history(request.state.owner, status, limit, decode(cursor))
        return History(
            items=[
                JobSummary(**metadata(request, row).model_dump(), result=row.get("summary"))
                for row in rows
            ],
            cursor=encode(next_key),
        )

    @app.get(JOB)
    def get(request: Request, job_id: str) -> Job:
        owner = request.state.owner
        row = store.get(owner, job_id)
        return Job(
            **metadata(request, row).model_dump(),
            result=store.result(owner, job_id, row["version"]) if row["version"] else None,
            categories=[
                asdict(c) for c in Policy.parse(row["policy"], row["catalog"]).categories.values()
            ],
        )

    @app.get(JOB + "/result")
    def download(
        request: Request, job_id: str, response: Response, version: int | None = Query(None, ge=1)
    ) -> Result:
        result = store.result(request.state.owner, job_id, version)
        response.headers["Content-Disposition"] = (
            f'attachment; filename="{result.JobID}-v{result.ResultVersion}.json"'
        )
        return result

    @app.get(JOB + "/source")
    def source(request: Request, job_id: str):
        data = store.source(request.state.owner, job_id)
        if len(data) > MAX_FILE:
            raise HTTPException(413, "Source too large")
        return Response(
            data,
            media_type=kind(data),
            headers={"Content-Disposition": "attachment", "Content-Security-Policy": "sandbox"},
        )

    @app.get(JOB + "/preview")
    def preview(request: Request, job_id: str, page: int = Query(1, ge=1, le=10)):
        job = store.get(request.state.owner, job_id)
        if not job["version"]:
            raise Conflict("Preview pending")
        data = store.source(request.state.owner, job_id)
        try:
            image, count = preview_image(data, page)
        except IndexError as exc:
            raise HTTPException(404, "Page missing") from exc
        except InvalidDocument as exc:
            raise HTTPException(422, "Cannot preview this document") from exc
        out = io.BytesIO()
        image.save(out, "JPEG", quality=90)
        return Response(out.getvalue(), media_type="image/jpeg", headers={"X-Pages": str(count)})

    @app.get(JOB + "/events")
    def events(
        request: Request,
        job_id: str,
        cursor: int = Query(0, ge=0),
        limit: int = Query(30, ge=1, le=100),
    ):
        return store.timeline(request.state.owner, job_id, cursor, limit)

    @app.post(
        JOB + "/reviews",
        responses={
            200: {
                "headers": {
                    "Review-Decision": {
                        "description": "On preview, echo this value to confirm the same decision.",
                        "schema": {"type": "string"},
                    }
                }
            },
            409: {"description": "Preview missing, changed decision or stale revision"},
        },
    )
    def review(
        request: Request,
        job_id: str,
        edit: Review,
        response: Response,
        preview: bool = False,
        decision: Annotated[
            str | None,
            Header(
                alias="Review-Decision",
                description="Required when preview is false. Echo the preview response header.",
            ),
        ] = None,
    ) -> Result:
        if "reviewer" not in request.state.groups:
            raise HTTPException(403, "Reviewer access required")
        result = store.review(request.state.owner, job_id, edit, preview, decision=decision)
        if isinstance(result, Proposal):
            response.headers["Review-Decision"] = result.decision
        return result

    @app.post(JOB + "/retry", status_code=202)
    def retry(request: Request, job_id: str) -> Job:
        if "operator" not in request.state.groups:
            raise HTTPException(403, "Operator access required")
        store.retry(request.state.owner, job_id)
        return get(request, job_id)

    return app


def local_app():
    if os.getenv("AWS_LAMBDA_FUNCTION_NAME") or os.getenv("INVOICE_LOCAL") != "1":
        raise RuntimeError("Set INVOICE_LOCAL=1 on a loopback development host")
    return app_for(
        Store(Path(os.getenv("INVOICE_HOME", "work/local"))),
        local=True,
        policy_path=Path(os.getenv("INVOICE_CATALOG", str(DEFAULT))),
    )
