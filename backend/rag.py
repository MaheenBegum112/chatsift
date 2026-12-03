"""Chatsift step 3: embeddings, ChromaDB search, and cited answers."""
from __future__ import annotations

import json
import os
import re
import threading
import time
from collections import deque
from datetime import datetime
from typing import Callable, Optional

import chromadb
from dotenv import load_dotenv
from google import genai

from anonymize import Anonymizer

load_dotenv()

# Model names change over time. Override them in .env without touching the code:
#   GEN_MODEL=...   EMBED_MODEL=...
EMBED_MODEL = os.getenv("EMBED_MODEL", "gemini-embedding-001")
GEN_MODEL = os.getenv("GEN_MODEL", "gemini-3.5-flash-lite")

# Free-tier Gemini embedding quota is ~100/minute; default to 90 to leave headroom.
EMBED_PER_MINUTE = int(os.getenv("EMBED_PER_MINUTE", "90"))

chroma = chromadb.Client()  # in memory: data disappears when the server restarts

_client: Optional[genai.Client] = None
_client_lock = threading.Lock()
_rate_lock = threading.Lock()
_embed_window: deque[tuple[float, int]] = deque()


def _get_client() -> genai.Client:
    """Lazily initialize the Gemini client so tests can import rag without an API key."""
    global _client
    with _client_lock:
        if _client is None:
            if not os.getenv("GEMINI_API_KEY"):
                raise RuntimeError("Add GEMINI_API_KEY to backend/.env")
            _client = genai.Client()
        return _client


def _is_rate_limit_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return "429" in msg or "resource_exhausted" in msg or "rate limit" in msg or "quota" in msg


def _is_model_not_found_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return "404" in msg or ("not_found" in msg and "model" in msg) or "is not found" in msg


def _wait_for_embed_quota(count: int) -> None:
    """Block until adding `count` embeddings stays under EMBED_PER_MINUTE in the last 60s."""
    limit = max(1, EMBED_PER_MINUTE)
    while True:
        with _rate_lock:
            now = time.monotonic()
            # Drop entries older than 60 seconds from the sliding window.
            while _embed_window and now - _embed_window[0][0] >= 60.0:
                _embed_window.popleft()

            used = sum(c for _, c in _embed_window)
            if used + count <= limit or used == 0:
                _embed_window.append((now, count))
                return

            # Wait until the oldest batch falls out of the 60s window.
            sleep_for = max(0.05, 60.0 - (now - _embed_window[0][0]) + 0.05)
        time.sleep(sleep_for)


def _embed_batch_with_retry(client: genai.Client, batch: list[str], max_retries: int = 3) -> list[list[float]]:
    """Call Gemini embeddings for one batch, retrying on 429 and explaining 404 model errors."""
    for attempt in range(max_retries + 1):
        _wait_for_embed_quota(len(batch))
        try:
            result = client.models.embed_content(model=EMBED_MODEL, contents=batch)
            return [e.values for e in result.embeddings]
        except Exception as exc:
            if _is_model_not_found_error(exc):
                raise RuntimeError(
                    f"Embedding model '{EMBED_MODEL}' was not found (404). "
                    "Please update EMBED_MODEL in backend/.env."
                ) from exc
            if _is_rate_limit_error(exc) and attempt < max_retries:
                backoff = 2 ** (attempt + 1)
                time.sleep(backoff)
                continue
            raise
    return []  # unreachable


def embed(
    texts: list[str],
    batch_size: int = 20,
    on_progress: Optional[Callable[[int, int], None]] = None,
) -> list[list[float]]:
    """Embed texts in rate-limited batches and optionally report progress (done, total)."""
    if not texts:
        return []
    client = _get_client()
    effective_batch = max(1, min(batch_size, max(1, EMBED_PER_MINUTE)))
    vectors: list[list[float]] = []
    total = len(texts)

    for i in range(0, total, effective_batch):
        batch = texts[i:i + effective_batch]
        vectors.extend(_embed_batch_with_retry(client, batch))
        if on_progress is not None:
            on_progress(len(vectors), total)
    return vectors


def add_chat(
    session_id: str,
    chunks: list[dict],
    anon: Anonymizer,
    on_progress: Optional[Callable[[int, int], None]] = None,
) -> None:
    """Hide names and numbers, embed every chunk, and store it under this session."""
    texts = [anon.anonymize(c["text"]) for c in chunks]  # only anonymized text leaves the server
    embeddings = embed(texts, on_progress=on_progress)
    collection = chroma.get_or_create_collection(session_id)
    collection.add(
        ids=[c["id"] for c in chunks],
        documents=texts,
        embeddings=embeddings,
        metadatas=[
            {
                "message_ids": json.dumps(c["message_ids"]),
                "start": c["start"].isoformat(),
                "end": c["end"].isoformat(),
            }
            for c in chunks
        ],
    )


def retrieve(session_id: str, question: str, k: int = 4) -> list[dict]:
    """Return the k chunks closest in meaning to the (already anonymized) question."""
    collection = chroma.get_collection(session_id)
    count = collection.count()
    if count == 0:
        return []
    q_vec = embed([question])[0]
    res = collection.query(query_embeddings=[q_vec], n_results=min(k, count))
    hits = []
    for text, meta, dist in zip(res["documents"][0], res["metadatas"][0], res["distances"][0]):
        hits.append({
            "text": text,
            "message_ids": json.loads(meta["message_ids"]),
            "start": datetime.fromisoformat(meta["start"]),
            "end": datetime.fromisoformat(meta["end"]),
            "distance": dist,
        })
    return hits


def _label(hit: dict) -> str:
    return f"{hit['start']:%d %b %Y, %H:%M} to {hit['end']:%H:%M}"


def answer(
    session_id: str,
    question: str,
    messages: dict,
    anon: Anonymizer,
    k: int = 4,
    max_sources: int = 20,
) -> dict:
    """Answer from the retrieved chunks. Returns {answer, found, sources}."""
    safe_question = anon.anonymize(question)  # names in the question are hidden too
    hits = retrieve(session_id, safe_question, k)
    context = "\n\n".join(f"[{i}] ({_label(h)})\n{h['text']}" for i, h in enumerate(hits, start=1))

    prompt = f"""You answer questions about a class group chat using ONLY the chat excerpts below.
- Each excerpt is a short conversation with its date and time.
- People appear as "Person 1", "Person 2" and so on. Refer to them the same way.
- If later messages correct or change an earlier answer, use the latest one.
- Keep the answer short (under five sentences).
- Cite the excerpts you used like [1] or [2].
- If the excerpts do not contain the answer, reply with exactly: NOT_FOUND

CHAT EXCERPTS:
{context}

QUESTION: {safe_question}
ANSWER:"""

    client = _get_client()
    try:
        response = client.models.generate_content(model=GEN_MODEL, contents=prompt)
    except Exception as exc:
        if _is_model_not_found_error(exc):
            raise RuntimeError(
                f"Generation model '{GEN_MODEL}' was not found (404). "
                "Please update GEN_MODEL in backend/.env."
            ) from exc
        if _is_rate_limit_error(exc):
            raise RuntimeError(
                "Gemini API rate limit reached (429). Please wait a moment and try again."
            ) from exc
        raise

    text = (response.text or "").strip()

    if "NOT_FOUND" in text:
        return {"answer": "I couldn't find this in the chat.", "found": False, "sources": []}

    # Which excerpts did the model cite? If it cited none, show all that were retrieved.
    cited_numbers = {int(n) for n in re.findall(r"\[(\d+)\]", text)}
    cited = [h for i, h in enumerate(hits, start=1) if i in cited_numbers] or hits

    # Sources come from the ORIGINAL messages, so the user sees real names.
    sources, seen = [], set()
    for h in cited:
        for mid in h["message_ids"]:
            msg = messages.get(mid)
            if msg is None or mid in seen:
                continue
            seen.add(mid)
            sources.append({
                "sender": msg.sender,
                "time": f"{msg.timestamp:%d %b %Y, %H:%M}",
                "text": msg.text,
            })

    clean_answer = anon.restore(re.sub(r"\s*\[\d+\]", "", text).strip())
    return {"answer": clean_answer, "found": True, "sources": sources[:max_sources]}


def delete_session(session_id: str) -> None:
    """Remove the ChromaDB collection for a session (idempotent)."""
    try:
        chroma.delete_collection(session_id)
    except Exception:
        pass
