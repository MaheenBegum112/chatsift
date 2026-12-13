import json
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import media
import rag
from anonymize import Anonymizer
from chat_parser import parse_chat
from chunker import chunk_messages
from observability import RateLimiter, record_metric

load_dotenv()


def parse_allowed_origins(raw: str | None = None) -> list[str]:
    """Parse comma-separated CORS origins from ALLOWED_ORIGINS env var."""
    value = raw if raw is not None else os.getenv(
        "ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
    )
    return [o.strip() for o in value.split(",") if o.strip()]


app = FastAPI(title="Chatsift")

app.add_middleware(
    CORSMiddleware,
    allow_origins=parse_allowed_origins(),
    allow_methods=["*"],
    allow_headers=["*"],
)

MAX_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_QUESTION_CHARS = int(os.getenv("MAX_QUESTION_CHARS", "500"))
SESSION_TTL_MINUTES = float(os.getenv("SESSION_TTL_MINUTES", "120"))
RATE_LIMIT_PER_MINUTE = int(os.getenv("RATE_LIMIT_PER_MINUTE", "30"))

rate_limiter = RateLimiter(limit_per_minute=RATE_LIMIT_PER_MINUTE)

# session_id -> {
#   "status": "processing" | "ready" | "error",
#   "done": int,
#   "total": int,
#   "error": str | None,
#   "messages": {id: Message},
#   "anon": Anonymizer,
#   "last_accessed": float,
# }
# Stored only in memory so chats disappear on server restart or TTL expiry.
SESSIONS: dict[str, dict[str, Any]] = {}
_SESSIONS_LOCK = threading.Lock()


class AskRequest(BaseModel):
    session_id: str
    question: str


class FeedbackRequest(BaseModel):
    session_id: str
    rating: Literal["up", "down"]
    comment: str | None = None


class StudyRequest(BaseModel):
    session_id: str
    topic: str


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


@app.middleware("http")
async def metrics_middleware(request: Request, call_next):
    start = time.perf_counter()
    rag.reset_last_rag_metrics()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        latency_ms = (time.perf_counter() - start) * 1000.0
        route = request.scope.get("route")
        endpoint = route.path if route is not None else request.url.path
        rag_meta = getattr(request.state, "rag_metrics", None) or {}
        record_metric(
            endpoint=endpoint,
            method=request.method,
            status_code=status_code,
            latency_ms=latency_ms,
            chunks_retrieved=rag_meta.get("chunks_retrieved"),
            tokens=rag_meta.get("tokens"),
        )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    # Return a clean error with no stack trace or internal details
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error. Please try again."},
    )


def cleanup_expired_sessions(now: float | None = None) -> int:
    """Remove sessions older than SESSION_TTL_MINUTES and delete their Chroma collections."""
    current = time.monotonic() if now is None else now
    ttl_seconds = max(0.0, SESSION_TTL_MINUTES * 60.0)
    expired_ids: list[str] = []

    with _SESSIONS_LOCK:
        for sid, data in list(SESSIONS.items()):
            # Do not expire an actively embedding upload mid-flight unless idle past TTL
            if current - data["last_accessed"] > ttl_seconds:
                expired_ids.append(sid)
                SESSIONS.pop(sid, None)

    for sid in expired_ids:
        rag.delete_session(sid)
    return len(expired_ids)


def _process_upload(session_id: str, chunks: list[dict], anon: Anonymizer) -> None:
    """Embed and index chunks in the background while updating session progress."""

    def on_progress(done: int, total: int) -> None:
        with _SESSIONS_LOCK:
            session = SESSIONS.get(session_id)
            if session is not None:
                session["done"] = done
                session["total"] = total
                session["last_accessed"] = time.monotonic()

    try:
        rag.add_chat(session_id, chunks, anon, on_progress=on_progress)
    except Exception as exc:
        rag.delete_session(session_id)
        with _SESSIONS_LOCK:
            session = SESSIONS.get(session_id)
            if session is not None:
                session["status"] = "error"
                session["error"] = str(exc)
        return

    # If the user deleted the session while embeddings were still running, clean up Chroma.
    with _SESSIONS_LOCK:
        session = SESSIONS.get(session_id)
        if session is None:
            deleted_mid_flight = True
        else:
            deleted_mid_flight = False
            session["status"] = "ready"
            session["done"] = len(chunks)
            session["total"] = len(chunks)
            session["last_accessed"] = time.monotonic()

    if deleted_mid_flight:
        rag.delete_session(session_id)


@app.get("/health")
def health() -> dict[str, str]:
    cleanup_expired_sessions()
    return {"status": "ok"}


@app.post("/upload")
async def upload(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    consent: str = Form("false"),
    media_ai_consent: str = Form("false"),
) -> dict[str, Any]:
    cleanup_expired_sessions()
    if not rate_limiter.allow(_client_ip(request)):
        raise HTTPException(status_code=429, detail="Too many requests. Please wait a minute and try again.")

    if consent != "true":
        raise HTTPException(status_code=400, detail="Consent is required.")

    filename = (file.filename or "").lower()
    if not (filename.endswith(".txt") or filename.endswith(".zip")):
        raise HTTPException(status_code=400, detail="Please upload a .txt or .zip file from WhatsApp's Export chat.")

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")

    media_summary: dict[str, int] | None = None
    if filename.endswith(".zip"):
        try:
            messages, media_summary = media.process_zip_export(
                data,
                media_ai_consent=(media_ai_consent == "true"),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    else:
        if not data.strip():
            raise HTTPException(status_code=400, detail="The uploaded file is empty.")
        if len(data) > MAX_BYTES:
            raise HTTPException(status_code=400, detail="File is too large (max 10 MB).")
        if b"\x00" in data:
            raise HTTPException(status_code=400, detail="File must be a valid UTF-8 plain text (.txt) WhatsApp export.")
        try:
            raw_text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise HTTPException(status_code=400, detail="File must be a valid UTF-8 plain text (.txt) WhatsApp export.")
        messages = parse_chat(raw_text)

    if not messages:
        raise HTTPException(status_code=400, detail="I couldn't read any messages. Is this a WhatsApp export?")

    chunks = chunk_messages(messages)
    if not chunks:
        raise HTTPException(status_code=400, detail="This chat has no useful text messages.")

    anon = Anonymizer(messages)
    session_id = str(uuid.uuid4())
    with _SESSIONS_LOCK:
        SESSIONS[session_id] = {
            "status": "processing",
            "done": 0,
            "total": len(chunks),
            "error": None,
            "media": media_summary,
            "messages": {m.id: m for m in messages},
            "anon": anon,
            "last_accessed": time.monotonic(),
        }

    background_tasks.add_task(_process_upload, session_id, chunks, anon)
    resp: dict[str, Any] = {
        "session_id": session_id,
        "messages": len(messages),
        "chunks": len(chunks),
        "status": "processing",
    }
    if media_summary is not None:
        resp["media"] = media_summary
    return resp


@app.get("/status/{session_id}")
def get_status(session_id: str) -> dict[str, Any]:
    cleanup_expired_sessions()
    with _SESSIONS_LOCK:
        session = SESSIONS.get(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Session not found. Please upload your chat again.")
        session["last_accessed"] = time.monotonic()
        payload: dict[str, Any] = {
            "status": session["status"],
            "done": session["done"],
            "total": session["total"],
        }
        if session.get("media") is not None:
            payload["media"] = session["media"]
        if session.get("error"):
            payload["error"] = session["error"]
        return payload


@app.post("/ask")
def ask(request: Request, req: AskRequest) -> dict[str, Any]:
    cleanup_expired_sessions()
    if not rate_limiter.allow(_client_ip(request)):
        raise HTTPException(status_code=429, detail="Too many requests. Please wait a minute and try again.")

    question = req.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Please type a question.")
    if len(question) > MAX_QUESTION_CHARS:
        raise HTTPException(
            status_code=400,
            detail=f"Question is too long (max {MAX_QUESTION_CHARS} characters).",
        )

    with _SESSIONS_LOCK:
        session = SESSIONS.get(req.session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Session not found. Please upload your chat again.")
        if session["status"] == "processing":
            raise HTTPException(
                status_code=409,
                detail="Your chat is still being processed. Please wait until it finishes.",
            )
        if session["status"] == "error":
            raise HTTPException(
                status_code=502,
                detail=session.get("error") or "Chat processing failed. Please upload your chat again.",
            )
        session["last_accessed"] = time.monotonic()
        messages = session["messages"]
        anon = session["anon"]

    try:
        result = rag.answer(req.session_id, question, messages, anon)
        request.state.rag_metrics = rag.get_last_rag_metrics()
        return result
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"The AI service failed: {e}")


@app.delete("/data/{session_id}")
def delete_data(session_id: str) -> dict[str, bool]:
    cleanup_expired_sessions()
    rag.delete_session(session_id)
    with _SESSIONS_LOCK:
        SESSIONS.pop(session_id, None)
    return {"deleted": True}


@app.post("/feedback")
def submit_feedback(req: FeedbackRequest) -> dict[str, bool]:
    """Store thumbs up/down rating and optional comment (never question, answer, or session_id)."""
    feedback_path = Path(os.getenv("FEEDBACK_FILE", "feedback.jsonl"))
    entry: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "rating": req.rating,
    }
    if req.comment and req.comment.strip():
        entry["comment"] = req.comment.strip()[:500]
    feedback_path.parent.mkdir(parents=True, exist_ok=True)
    with feedback_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    return {"saved": True}


def _get_ready_session(session_id: str) -> dict[str, Any]:
    cleanup_expired_sessions()
    with _SESSIONS_LOCK:
        session = SESSIONS.get(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Session not found. Please upload your chat again.")
        if session["status"] == "processing":
            raise HTTPException(status_code=409, detail="Your chat is still being processed. Please wait until it finishes.")
        if session["status"] == "error":
            raise HTTPException(status_code=502, detail=session.get("error") or "Chat processing failed.")
        session["last_accessed"] = time.monotonic()
        return session


@app.post("/notes")
def create_notes(request: Request, req: StudyRequest) -> dict[str, Any]:
    if not rate_limiter.allow(_client_ip(request)):
        raise HTTPException(status_code=429, detail="Too many requests. Please wait a minute and try again.")
    topic = req.topic.strip()
    if not topic:
        raise HTTPException(status_code=400, detail="Please enter a topic.")
    if len(topic) > MAX_QUESTION_CHARS:
        raise HTTPException(status_code=400, detail=f"Topic is too long (max {MAX_QUESTION_CHARS} characters).")
    session = _get_ready_session(req.session_id)
    try:
        return rag.generate_notes(req.session_id, topic, session["messages"], session["anon"])
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"The AI service failed: {e}")


@app.post("/flashcards")
def create_flashcards(request: Request, req: StudyRequest) -> dict[str, Any]:
    if not rate_limiter.allow(_client_ip(request)):
        raise HTTPException(status_code=429, detail="Too many requests. Please wait a minute and try again.")
    topic = req.topic.strip()
    if not topic:
        raise HTTPException(status_code=400, detail="Please enter a topic.")
    if len(topic) > MAX_QUESTION_CHARS:
        raise HTTPException(status_code=400, detail=f"Topic is too long (max {MAX_QUESTION_CHARS} characters).")
    session = _get_ready_session(req.session_id)
    try:
        return rag.generate_flashcards(req.session_id, topic, session["messages"], session["anon"])
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"The AI service failed: {e}")
