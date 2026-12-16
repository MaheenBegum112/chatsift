import json
import html
import io
import os
import re
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv
from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

import auth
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
app.include_router(auth.router)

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
_DOCUMENT_REQUEST_RE = re.compile(
    r"\b(?:return|give|send|share|provide|download|open|show|fetch|get|retrieve|want|need)\b"
    r".{0,80}\b(?:pdfs?|documents?|files?|attachments?)\b"
    r"|\b(?:pdfs?|documents?|files?|attachments?)\b.{0,80}"
    r"\b(?:return|give|send|share|provide|download|open|show|fetch|get|retrieve|want|need)\b",
    re.IGNORECASE,
)
_PDF_NAME_STOP_WORDS = {
    "a", "all", "an", "and", "attachment", "attachments", "document", "documents",
    "download", "each", "every", "export", "fetch", "file", "files", "from", "get",
    "give", "me", "my", "need", "of", "open", "original", "pdf", "pdfs", "please",
    "provide", "return", "retrieve", "send", "share", "show", "the", "uploaded", "want",
}
_PDF_NAME_TOKEN_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)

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


class AnswerPdfRequest(BaseModel):
    session_id: str
    question: str
    answer: str
    sources: list[dict[str, Any]] = []


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _requested_pdf_files(question: str, filenames: list[str]) -> list[str]:
    """Choose PDFs named or described by the question; generic requests include all PDFs."""
    normalized_question = question.casefold()
    exact_matches = [name for name in filenames if name.casefold() in normalized_question]
    if exact_matches:
        return exact_matches

    terms = {
        term.casefold()
        for term in _PDF_NAME_TOKEN_RE.findall(question)
        if term.casefold() not in _PDF_NAME_STOP_WORDS
    }
    if not terms:
        return filenames

    return [
        name
        for name in filenames
        if terms.intersection(
            term.casefold()
            for term in _PDF_NAME_TOKEN_RE.findall(Path(name).stem)
        )
    ]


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
    current_user: dict[str, str] = Depends(auth.get_current_user),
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
    pdf_files: dict[str, bytes] = {}
    if filename.endswith(".zip"):
        try:
            messages, media_summary, pdf_files = media.process_zip_export_with_files(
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
            "pdf_files": pdf_files,
            "upload_format": "zip" if filename.endswith(".zip") else "txt",
            "user_id": current_user["id"],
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
    resp["pdf_files"] = sorted(pdf_files)
    return resp


@app.get("/status/{session_id}")
def get_status(
    session_id: str,
    current_user: dict[str, str] = Depends(auth.get_current_user),
) -> dict[str, Any]:
    cleanup_expired_sessions()
    with _SESSIONS_LOCK:
        session = SESSIONS.get(session_id)
        if session is None or session.get("user_id") != current_user["id"]:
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
def ask(
    request: Request,
    req: AskRequest,
    current_user: dict[str, str] = Depends(auth.get_current_user),
) -> dict[str, Any]:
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
        if session is None or session.get("user_id") != current_user["id"]:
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
        pdf_files = session.get("pdf_files") or {}
        upload_format = session.get("upload_format", "txt")

    if _DOCUMENT_REQUEST_RE.search(question):
        filenames = sorted(pdf_files)
        documents = _requested_pdf_files(question, filenames)
        if documents:
            return {
                "answer": "Here are the original PDF documents from your uploaded export.",
                "found": True,
                "sources": [],
                "documents": [{"filename": name} for name in documents],
            }
        if filenames:
            return {
                "answer": "I couldn't find an uploaded PDF matching that request. Available PDFs: "
                + ", ".join(filenames),
                "found": False,
                "sources": [],
                "documents": [],
            }
        mentioned_pdfs = sorted({
            message.attachment
            for message in messages.values()
            if (message.attachment or "").lower().endswith(".pdf")
        })
        if mentioned_pdfs:
            filenames_text = ", ".join(mentioned_pdfs)
            if upload_format == "zip":
                explanation = (
                    "The chat mentions these PDF attachments, but the uploaded ZIP doesn't contain "
                    f"their original files: {filenames_text}. Re-export the chat with \"Include media\" "
                    "and check that the PDFs are included in the ZIP."
                )
            else:
                explanation = (
                    "I found PDF attachment names in the chat, but this .txt file doesn't contain "
                    f"the original files: {filenames_text}. Upload the WhatsApp \"Include media\" "
                    ".zip export to retrieve the PDFs themselves."
                )
            return {
                "answer": explanation,
                "found": False,
                "sources": [],
                "documents": [],
            }
        if upload_format == "zip":
            explanation = (
                "The uploaded ZIP contains no original PDF files. Re-export the chat with "
                "\"Include media\" and check that the PDFs are included in the ZIP."
            )
        else:
            explanation = (
                "This .txt upload contains no original PDF files. Upload the WhatsApp "
                "\"Include media\" .zip export to retrieve PDFs."
            )
        return {
            "answer": explanation,
            "found": False,
            "sources": [],
            "documents": [],
        }

    try:
        result = rag.answer(req.session_id, question, messages, anon)
        request.state.rag_metrics = rag.get_last_rag_metrics()
        return result
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"The AI service failed: {e}")


@app.get("/pdf/{session_id}/{filename}")
def download_original_pdf(
    session_id: str,
    filename: str,
    current_user: dict[str, str] = Depends(auth.get_current_user),
) -> Response:
    cleanup_expired_sessions()
    with _SESSIONS_LOCK:
        session = SESSIONS.get(session_id)
        if session is None or session.get("user_id") != current_user["id"]:
            raise HTTPException(status_code=404, detail="Session not found. Please upload your chat again.")
        if session["status"] == "processing":
            raise HTTPException(status_code=409, detail="Your chat is still being processed.")
        if session["status"] == "error":
            raise HTTPException(status_code=502, detail="Chat processing failed.")
        pdf_files = session.get("pdf_files") or {}
        pdf_bytes = pdf_files.get(filename)
        session["last_accessed"] = time.monotonic()

    if pdf_bytes is None:
        raise HTTPException(status_code=404, detail="PDF not found in this chat session.")

    safe_name = filename.replace('"', "")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{safe_name}"'},
    )


@app.post("/answer/pdf")
def create_answer_pdf(
    request: Request,
    req: AnswerPdfRequest,
    current_user: dict[str, str] = Depends(auth.get_current_user),
) -> Response:
    cleanup_expired_sessions()
    if not rate_limiter.allow(_client_ip(request)):
        raise HTTPException(status_code=429, detail="Too many requests. Please wait a minute and try again.")

    _get_ready_session(req.session_id, current_user["id"])
    question = req.question.strip()
    answer = req.answer.strip()
    if not question or not answer:
        raise HTTPException(status_code=400, detail="Question and answer are required.")

    buffer = io.BytesIO()
    styles = getSampleStyleSheet()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        rightMargin=54,
        leftMargin=54,
        topMargin=54,
        bottomMargin=54,
        title="ChatSift Answer",
    )
    story = [
        Paragraph("ChatSift Answer", styles["Title"]),
        Spacer(1, 12),
        Paragraph("<b>Question</b>", styles["Heading2"]),
        Paragraph(html.escape(question), styles["BodyText"]),
        Spacer(1, 10),
        Paragraph("<b>Answer</b>", styles["Heading2"]),
        Paragraph(html.escape(answer).replace("\n", "<br/>"), styles["BodyText"]),
    ]

    if req.sources:
        story.extend([Spacer(1, 12), Paragraph("<b>Sources</b>", styles["Heading2"])])
        for index, source in enumerate(req.sources, start=1):
            sender = html.escape(str(source.get("sender") or "Unknown"))
            time_text = html.escape(str(source.get("time") or ""))
            text = html.escape(str(source.get("text") or "")).replace("\n", "<br/>")
            attachment = html.escape(str(source.get("attachment") or ""))
            attachment_text = f"<br/><i>Attachment: {attachment}</i>" if attachment else ""
            story.append(
                Paragraph(
                    f"<b>{index}. {sender}</b>"
                    f"{f' - {time_text}' if time_text else ''}"
                    f"<br/>{text}{attachment_text}",
                    styles["BodyText"],
                )
            )
            story.append(Spacer(1, 8))

    doc.build(story)
    pdf_bytes = buffer.getvalue()
    if not pdf_bytes:
        raise HTTPException(status_code=500, detail="Could not generate the PDF.")

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="chatsift-answer.pdf"'},
    )


@app.delete("/data/{session_id}")
def delete_data(
    session_id: str,
    current_user: dict[str, str] = Depends(auth.get_current_user),
) -> dict[str, bool]:
    cleanup_expired_sessions()
    with _SESSIONS_LOCK:
        session = SESSIONS.get(session_id)
        if session is not None and session.get("user_id") != current_user["id"]:
            raise HTTPException(status_code=404, detail="Session not found. Please upload your chat again.")
    rag.delete_session(session_id)
    with _SESSIONS_LOCK:
        SESSIONS.pop(session_id, None)
    return {"deleted": True}


@app.post("/feedback")
def submit_feedback(
    req: FeedbackRequest,
    _current_user: dict[str, str] = Depends(auth.get_current_user),
) -> dict[str, bool]:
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


def _get_ready_session(session_id: str, user_id: str) -> dict[str, Any]:
    cleanup_expired_sessions()
    with _SESSIONS_LOCK:
        session = SESSIONS.get(session_id)
        if session is None or session.get("user_id") != user_id:
            raise HTTPException(status_code=404, detail="Session not found. Please upload your chat again.")
        if session["status"] == "processing":
            raise HTTPException(status_code=409, detail="Your chat is still being processed. Please wait until it finishes.")
        if session["status"] == "error":
            raise HTTPException(status_code=502, detail=session.get("error") or "Chat processing failed.")
        session["last_accessed"] = time.monotonic()
        return session


@app.post("/notes")
def create_notes(
    request: Request,
    req: StudyRequest,
    current_user: dict[str, str] = Depends(auth.get_current_user),
) -> dict[str, Any]:
    if not rate_limiter.allow(_client_ip(request)):
        raise HTTPException(status_code=429, detail="Too many requests. Please wait a minute and try again.")
    topic = req.topic.strip()
    if not topic:
        raise HTTPException(status_code=400, detail="Please enter a topic.")
    if len(topic) > MAX_QUESTION_CHARS:
        raise HTTPException(status_code=400, detail=f"Topic is too long (max {MAX_QUESTION_CHARS} characters).")
    session = _get_ready_session(req.session_id, current_user["id"])
    try:
        return rag.generate_notes(req.session_id, topic, session["messages"], session["anon"])
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"The AI service failed: {e}")


@app.post("/flashcards")
def create_flashcards(
    request: Request,
    req: StudyRequest,
    current_user: dict[str, str] = Depends(auth.get_current_user),
) -> dict[str, Any]:
    if not rate_limiter.allow(_client_ip(request)):
        raise HTTPException(status_code=429, detail="Too many requests. Please wait a minute and try again.")
    topic = req.topic.strip()
    if not topic:
        raise HTTPException(status_code=400, detail="Please enter a topic.")
    if len(topic) > MAX_QUESTION_CHARS:
        raise HTTPException(status_code=400, detail=f"Topic is too long (max {MAX_QUESTION_CHARS} characters).")
    session = _get_ready_session(req.session_id, current_user["id"])
    try:
        return rag.generate_flashcards(req.session_id, topic, session["messages"], session["anon"])
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"The AI service failed: {e}")
