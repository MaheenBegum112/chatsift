import os
import threading
import time
import uuid
from typing import Any

from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import rag
from anonymize import Anonymizer
from chat_parser import parse_chat
from chunker import chunk_messages

load_dotenv()

app = FastAPI(title="Chatsift")

# Allow the React dev server (Vite) to call this API
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

MAX_BYTES = 10 * 1024 * 1024  # 10 MB
SESSION_TTL_MINUTES = float(os.getenv("SESSION_TTL_MINUTES", "120"))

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
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    consent: str = Form("false"),
) -> dict[str, Any]:
    cleanup_expired_sessions()

    if consent != "true":
        raise HTTPException(status_code=400, detail="Consent is required.")
    if not (file.filename or "").lower().endswith(".txt"):
        raise HTTPException(status_code=400, detail="Please upload the .txt file from WhatsApp's Export chat.")

    data = await file.read()
    if len(data) > MAX_BYTES:
        raise HTTPException(status_code=400, detail="File is too large (max 10 MB).")

    messages = parse_chat(data.decode("utf-8", errors="replace"))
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
            "messages": {m.id: m for m in messages},
            "anon": anon,
            "last_accessed": time.monotonic(),
        }

    background_tasks.add_task(_process_upload, session_id, chunks, anon)
    return {
        "session_id": session_id,
        "messages": len(messages),
        "chunks": len(chunks),
        "status": "processing",
    }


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
        if session.get("error"):
            payload["error"] = session["error"]
        return payload


@app.post("/ask")
def ask(req: AskRequest) -> dict[str, Any]:
    cleanup_expired_sessions()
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

    if not req.question.strip():
        raise HTTPException(status_code=400, detail="Please type a question.")

    try:
        return rag.answer(req.session_id, req.question, messages, anon)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"The AI service failed: {e}")


@app.delete("/data/{session_id}")
def delete_data(session_id: str) -> dict[str, bool]:
    cleanup_expired_sessions()
    rag.delete_session(session_id)
    with _SESSIONS_LOCK:
        SESSIONS.pop(session_id, None)
    return {"deleted": True}
