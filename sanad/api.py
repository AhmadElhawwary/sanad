"""HTTP API and the web page.

    uvicorn sanad.api:create_app --factory --port 8000
"""
from __future__ import annotations

import json
import logging
import os
import pathlib
import time
import uuid

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .ingest import UnsupportedFile
from .pipeline import QAService

MAX_UPLOAD_BYTES = int(os.environ.get("SANAD_MAX_UPLOAD_MB", "5")) * 1024 * 1024
STATIC = pathlib.Path(__file__).parent / "static"
DEMO_CORPUS = pathlib.Path(__file__).resolve().parent.parent / "data" / "corpus"


class JsonFormatter(logging.Formatter):
    def format(self, record):
        out = {"level": record.levelname, "logger": record.name, "msg": record.getMessage()}
        for key in ("request_id", "path", "status", "ms"):
            if hasattr(record, key):
                out[key] = getattr(record, key)
        return json.dumps(out, ensure_ascii=False)


def _setup_logging() -> None:
    h = logging.StreamHandler()
    h.setFormatter(JsonFormatter())
    root = logging.getLogger("sanad")
    if not root.handlers:
        root.addHandler(h)
        root.setLevel(logging.INFO)
        root.propagate = False


def error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


def create_app(service: QAService | None = None) -> FastAPI:
    _setup_logging()
    log = logging.getLogger("sanad.http")
    svc = service or QAService.from_env()
    if service is None and os.environ.get("SANAD_SEED_DEMO", "1") == "1" and not svc.store.list_documents():
        svc.load_folder(DEMO_CORPUS)

    app = FastAPI(title="Sanad", version="1.0.0", docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.state.svc = svc
    app.state.counters = {"questions": 0, "refusals": 0, "uploads": 0}

    @app.middleware("http")
    async def request_log(request: Request, call_next):
        rid = request.headers.get("x-request-id", "")[:64] or uuid.uuid4().hex[:12]
        t0 = time.perf_counter()
        response = await call_next(request)
        ms = round((time.perf_counter() - t0) * 1000, 1)
        response.headers["X-Request-ID"] = rid
        if request.url.path.startswith("/api"):
            log.info("request", extra={"request_id": rid, "path": request.url.path, "status": response.status_code, "ms": ms})
        return response

    @app.exception_handler(HTTPException)
    async def http_error(_request: Request, exc: HTTPException):
        detail = exc.detail if isinstance(exc.detail, dict) else {"code": "error", "message": str(exc.detail)}
        return JSONResponse({"error": detail}, status_code=exc.status_code)

    @app.exception_handler(Exception)
    async def unhandled(_request: Request, exc: Exception):
        log.exception("unhandled error")
        return JSONResponse({"error": {"code": "internal", "message": "Something went wrong."}}, status_code=500)

    from fastapi.exceptions import RequestValidationError

    @app.exception_handler(RequestValidationError)
    async def invalid(_request: Request, exc: RequestValidationError):
        return JSONResponse({"error": {"code": "invalid_request", "message": "The request is not valid.",
                                       "details": json.loads(json.dumps(exc.errors(), default=str))}}, status_code=422)

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    @app.get("/api/info")
    def info():
        docs = svc.store.list_documents()
        return {"mode": svc.mode, "documents": len(docs), "chunks": sum(d["chunks"] for d in docs),
                **app.state.counters}

    @app.get("/api/documents")
    def list_documents():
        return {"documents": svc.store.list_documents()}

    @app.post("/api/documents", status_code=201)
    async def upload(file: UploadFile = File(...)):
        data = await file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise error(413, "too_large", f"Files can be up to {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
        name = pathlib.Path(file.filename or "upload.txt").name[:200]
        try:
            info, created = svc.add_file(name, data)
        except UnsupportedFile as e:
            raise error(415, "unsupported_file", str(e)) from e
        except Exception as e:  # a broken PDF, for instance
            raise error(422, "unreadable_file", "This file could not be read.") from e
        app.state.counters["uploads"] += int(created)
        return JSONResponse({"document": info, "created": created}, status_code=201 if created else 200)

    @app.get("/api/documents/{doc_id}")
    def get_document(doc_id: int):
        doc = svc.store.get_document(doc_id)
        if not doc:
            raise error(404, "not_found", "No such document.")
        return {"id": doc.id, "title": doc.title, "filename": doc.filename, "language": doc.language, "text": doc.text}

    @app.delete("/api/documents/{doc_id}", status_code=204)
    def delete_document(doc_id: int):
        if not svc.store.delete_document(doc_id):
            raise error(404, "not_found", "No such document.")

    @app.post("/api/ask")
    def ask(body: AskIn):
        q = body.question.strip()
        if not q:
            raise error(422, "empty_question", "Please type a question.")
        out = svc.ask(q)
        app.state.counters["questions"] += 1
        app.state.counters["refusals"] += int(not out["answerable"])
        return out

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    return app


# Run with: uvicorn sanad.api:create_app --factory
