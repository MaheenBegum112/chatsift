"""Chatsift step 3: embeddings, ChromaDB search, and cited answers."""
from __future__ import annotations

import contextvars
import hashlib
import json
import os
import re
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

import chromadb
from dotenv import load_dotenv
from google import genai

from anonymize import Anonymizer
from experiments import expand_with_neighbors, hybrid_search, order_chunks_chronologically
from retrieval_config import RetrievalConfig

load_dotenv()

# Model names change over time. Override them in .env without touching the code:
#   GEN_MODEL=...   EMBED_MODEL=...
EMBED_MODEL = os.getenv("EMBED_MODEL", "gemini-embedding-2")
GEN_MODEL = os.getenv("GEN_MODEL", "gemini-3.5-flash-lite")

# Leave headroom under the common 30k free-tier embedding-token quota.
EMBED_PER_MINUTE = int(os.getenv("EMBED_PER_MINUTE", "90"))
EMBED_TOKENS_PER_MINUTE = int(os.getenv("EMBED_TOKENS_PER_MINUTE", "25000"))
EMBED_CACHE_DIR = os.getenv("EMBED_CACHE_DIR", ".embedding_cache")

chroma = chromadb.Client()  # in memory: data disappears when the server restarts
_SESSION_CHUNKS: dict[str, list[dict[str, Any]]] = {}  # anonymized chunks per session for BM25/neighbors

_client: Optional[genai.Client] = None
_client_lock = threading.Lock()
_rate_lock = threading.Lock()
_embed_window: deque[tuple[float, int, int]] = deque()
_last_rag_metrics: contextvars.ContextVar[Optional[dict[str, Any]]] = contextvars.ContextVar(
    "last_rag_metrics", default=None
)


def reset_last_rag_metrics() -> None:
    """Clear per-request RAG metrics before handling a new request."""
    _last_rag_metrics.set(None)


def get_last_rag_metrics() -> Optional[dict[str, Any]]:
    """Return {chunks_retrieved, tokens} from the most recent answer() call, if any."""
    return _last_rag_metrics.get()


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


def _wait_for_embed_quota(token_count: int, request_count: int = 1) -> None:
    """Block until requests and estimated input tokens stay under their per-minute limits."""
    request_limit = max(1, EMBED_PER_MINUTE)
    token_limit = max(1, EMBED_TOKENS_PER_MINUTE)
    token_count = max(1, token_count)
    while True:
        with _rate_lock:
            now = time.monotonic()
            # Drop requests older than 60 seconds from the sliding windows.
            while _embed_window and now - _embed_window[0][0] >= 60.0:
                _embed_window.popleft()

            used_requests = sum(requests for _, requests, _ in _embed_window)
            used_tokens = sum(tokens for _, _, tokens in _embed_window)
            if (
                used_requests + request_count <= request_limit
                and used_tokens + token_count <= token_limit
            ) or not _embed_window:
                _embed_window.append((now, request_count, token_count))
                return

            # Wait for the oldest usage to leave the rolling 60-second window.
            sleep_for = max(0.05, 60.0 - (now - _embed_window[0][0]) + 0.05)
        time.sleep(sleep_for)


def _estimate_token_count(text: str) -> int:
    """Conservatively estimate input tokens from UTF-8 bytes for quota pacing."""
    return max(1, len(text.encode("utf-8")))


def _rate_limit_retry_delay(exc: Exception, attempt: int) -> float:
    """Use a provider-supplied retry delay when present, with exponential fallback."""
    match = re.search(r"retryDelay['\"]?\s*:\s*['\"](\d+(?:\.\d+)?)s", str(exc), re.IGNORECASE)
    if match:
        return max(float(match.group(1)), 1.0)
    return float(2 ** (attempt + 1))


def _embed_batch_with_retry(client: genai.Client, batch: list[str], max_retries: int = 3) -> list[list[float]]:
    """Call Gemini embeddings for one batch, retrying on 429 and explaining 404 model errors."""
    if EMBED_MODEL == "gemini-embedding-2":
        vectors: list[list[float]] = []
        for text in batch:
            for attempt in range(max_retries + 1):
                _wait_for_embed_quota(_estimate_token_count(text))
                try:
                    result = client.models.embed_content(model=EMBED_MODEL, contents=text)
                    if not result.embeddings:
                        raise RuntimeError("Gemini returned no embedding for the input text.")
                    vectors.append(result.embeddings[0].values)
                    break
                except Exception as exc:
                    if _is_model_not_found_error(exc):
                        raise RuntimeError(
                            f"Embedding model '{EMBED_MODEL}' was not found or is unavailable for this API key. "
                            "Check EMBED_MODEL and GEMINI_API_KEY in backend/.env."
                        ) from exc
                    if _is_rate_limit_error(exc) and attempt < max_retries:
                        time.sleep(_rate_limit_retry_delay(exc, attempt))
                        continue
                    if _is_rate_limit_error(exc):
                        raise RuntimeError(
                            "Gemini embedding quota is still exceeded after retries. "
                            "Wait before retrying the upload or check your AI Studio quota and billing."
                        ) from exc
                    raise
        return vectors

    for attempt in range(max_retries + 1):
        token_count = sum(_estimate_token_count(text) for text in batch)
        _wait_for_embed_quota(token_count)
        try:
            result = client.models.embed_content(model=EMBED_MODEL, contents=batch)
            return [e.values for e in result.embeddings]
        except Exception as exc:
            if _is_model_not_found_error(exc):
                raise RuntimeError(
                    f"Embedding model '{EMBED_MODEL}' was not found or is unavailable for this API key. "
                    "Check EMBED_MODEL and GEMINI_API_KEY in backend/.env."
                ) from exc
            if _is_rate_limit_error(exc) and attempt < max_retries:
                time.sleep(_rate_limit_retry_delay(exc, attempt))
                continue
            if _is_rate_limit_error(exc):
                raise RuntimeError(
                    "Gemini embedding quota is still exceeded after retries. "
                    "Wait before retrying the upload or check your AI Studio quota and billing."
                ) from exc
            raise
    return []  # unreachable


def _cache_path(text: str) -> Path:
    key = hashlib.sha256(f"{EMBED_MODEL}\n{text}".encode("utf-8")).hexdigest()
    return Path(EMBED_CACHE_DIR) / f"{key}.json"


def _read_cached_embedding(text: str) -> Optional[list[float]]:
    path = _cache_path(text)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else None
    except (OSError, json.JSONDecodeError):
        return None


def _write_cached_embedding(text: str, vector: list[float]) -> None:
    path = _cache_path(text)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(vector), encoding="utf-8")
    except OSError:
        pass


def embed(
    texts: list[str],
    batch_size: int = 20,
    on_progress: Optional[Callable[[int, int], None]] = None,
    use_cache: bool = True,
) -> list[list[float]]:
    """Embed texts in rate-limited batches, using disk cache when enabled."""
    if not texts:
        return []

    total = len(texts)
    results: list[Optional[list[float]]] = [None] * total
    missing_indices: list[int] = []
    missing_texts: list[str] = []

    if use_cache:
        for idx, text in enumerate(texts):
            cached = _read_cached_embedding(text)
            if cached is not None:
                results[idx] = cached
            else:
                missing_indices.append(idx)
                missing_texts.append(text)
    else:
        missing_indices = list(range(total))
        missing_texts = list(texts)

    done_count = total - len(missing_texts)
    if on_progress is not None and done_count > 0:
        on_progress(done_count, total)

    if missing_texts:
        client = _get_client()
        effective_batch = max(1, min(batch_size, max(1, EMBED_PER_MINUTE)))
        for i in range(0, len(missing_texts), effective_batch):
            batch = missing_texts[i:i + effective_batch]
            batch_vecs = _embed_batch_with_retry(client, batch)
            for offset, vec in enumerate(batch_vecs):
                orig_idx = missing_indices[i + offset]
                results[orig_idx] = vec
                if use_cache:
                    _write_cached_embedding(batch[offset], vec)
            done_count += len(batch_vecs)
            if on_progress is not None:
                on_progress(done_count, total)

    return [v for v in results if v is not None]


def add_chat(
    session_id: str,
    chunks: list[dict],
    anon: Anonymizer,
    on_progress: Optional[Callable[[int, int], None]] = None,
    use_cache: bool = True,
) -> None:
    """Hide names and numbers, embed every chunk, and store it under this session."""
    texts = [anon.anonymize(c["text"]) for c in chunks]  # only anonymized text leaves the server
    embeddings = embed(texts, on_progress=on_progress, use_cache=use_cache)
    _SESSION_CHUNKS[session_id] = [
        {**c, "text": t} for c, t in zip(chunks, texts)
    ]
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


def retrieve(
    session_id: str,
    question: str,
    k: int = 4,
    config: Optional[RetrievalConfig] = None,
) -> list[dict]:
    """Return the k chunks closest in meaning to the (already anonymized) question."""
    cfg = config or RetrievalConfig.from_env()
    effective_k = k if config is None else cfg.k
    collection = chroma.get_collection(session_id)
    count = collection.count()
    if count == 0:
        return []

    all_chunks = _SESSION_CHUNKS.get(session_id, [])
    if cfg.retrieval_mode == "bm25" and all_chunks:
        hits = hybrid_search(question, [], all_chunks, k=effective_k, retrieval_mode="bm25")
    else:
        n_fetch = min(max(effective_k * 2, 10), count) if cfg.retrieval_mode == "hybrid" else min(effective_k, count)
        q_vec = embed([question])[0]
        res = collection.query(query_embeddings=[q_vec], n_results=n_fetch)
        hits = []
        for cid, text, meta, dist in zip(
            res["ids"][0], res["documents"][0], res["metadatas"][0], res["distances"][0]
        ):
            hits.append({
                "id": cid,
                "text": text,
                "message_ids": json.loads(meta["message_ids"]),
                "start": datetime.fromisoformat(meta["start"]),
                "end": datetime.fromisoformat(meta["end"]),
                "distance": dist,
            })
        if cfg.retrieval_mode == "hybrid" and all_chunks:
            hits = hybrid_search(question, hits, all_chunks, k=effective_k, retrieval_mode="hybrid")

    if cfg.neighbor_chunks > 0 and all_chunks:
        hits = expand_with_neighbors(hits, all_chunks, neighbor_chunks=cfg.neighbor_chunks)
    if cfg.order_chronologically:
        hits = order_chunks_chronologically(hits)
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
    config: Optional[RetrievalConfig] = None,
) -> dict:
    """Answer from the retrieved chunks. Returns {answer, found, sources}."""
    safe_question = anon.anonymize(question)  # names in the question are hidden too
    hits = retrieve(session_id, safe_question, k) if config is None else retrieve(session_id, safe_question, k, config=config)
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

    # Record safe retrieval & token counts (no chat text) for observability
    usage = getattr(response, "usage_metadata", None)
    tokens = None
    if usage is not None:
        tokens = {
            "prompt": getattr(usage, "prompt_token_count", None),
            "output": getattr(usage, "candidates_token_count", None),
            "total": getattr(usage, "total_token_count", None),
        }
    _last_rag_metrics.set({"chunks_retrieved": len(hits), "tokens": tokens})

    if "NOT_FOUND" in text:
        return {"answer": "I couldn't find this in the chat.", "found": False, "sources": []}

    # Which excerpts did the model cite? If it cited none, show all that were retrieved.
    cited_numbers = {int(n) for n in re.findall(r"\[(\d+)\]", text)}
    cited = [h for i, h in enumerate(hits, start=1) if i in cited_numbers] or hits

    # Sources come from the ORIGINAL messages, so the user sees real names.
    sources = _sources_for_hits(cited, messages, max_sources=max_sources)

    clean_answer = anon.restore(re.sub(r"\s*\[\d+\]", "", text).strip())

    # Confidence badge: off by default; when calibrated float is set, flag if best hit distance > threshold
    raw_thresh = os.getenv("CONFIDENCE_THRESHOLD", "off").strip().lower()
    low_confidence: Optional[bool] = None
    if raw_thresh not in ("", "off", "none"):
        try:
            thresh = float(raw_thresh)
            dists = [float(h["distance"]) for h in hits if h.get("distance") is not None]
            if dists:
                low_confidence = min(dists) > thresh
        except ValueError:
            low_confidence = None

    cfg = config or RetrievalConfig.from_env()
    debug_info = {
        "chunks": [
            {
                "start": f"{h['start']:%d %b %Y, %H:%M}",
                "end": f"{h['end']:%H:%M}",
                "distance": round(float(h["distance"]), 4) if h.get("distance") is not None else None,
                "anonymized_text": h["text"],
            }
            for h in hits
        ],
        "config": cfg.to_dict(),
    }

    return {"answer": clean_answer, "found": True, "sources": sources, "debug": debug_info} if low_confidence is None else {"answer": clean_answer, "found": True, "sources": sources, "debug": debug_info, "low_confidence": low_confidence}


def _message_kind(msg: Any) -> str:
    att = getattr(msg, "attachment", None) or ""
    low = att.lower()
    if low.endswith(".pdf"):
        return "pdf"
    if any(low.endswith(ext) for ext in (".jpg", ".jpeg", ".png", ".webp")):
        return "image"
    return "message"


def _sources_for_hits(hits: list[dict], messages: dict, max_sources: int = 20) -> list[dict]:
    """Build deduplicated original-message source cards from retrieved chunks."""
    sources, seen = [], set()
    for h in hits:
        for mid in h["message_ids"]:
            msg = messages.get(mid)
            if msg is None or mid in seen:
                continue
            seen.add(mid)
            entry: dict[str, Any] = {
                "id": msg.id,
                "sender": msg.sender,
                "time": f"{msg.timestamp:%d %b %Y, %H:%M}",
                "text": msg.text,
                "kind": _message_kind(msg),
            }
            if getattr(msg, "attachment", None):
                entry["attachment"] = msg.attachment
            sources.append(entry)
    return sources[:max_sources]


def _parse_json_block(raw: str) -> Any:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return json.loads(cleaned)


def generate_notes(
    session_id: str,
    topic: str,
    messages: dict,
    anon: Anonymizer,
    k: int = 4,
) -> dict[str, Any]:
    """Generate structured revision notes for `topic`, each point citing source messages."""
    safe_topic = anon.anonymize(topic)
    hits = retrieve(session_id, safe_topic, k=k)
    if not hits:
        return {"found": False, "topic": topic, "notes": [], "message": "I couldn't find enough on this topic in the chat."}

    context = "\n\n".join(f"[{i}] ({_label(h)})\n{h['text']}" for i, h in enumerate(hits, start=1))
    prompt = f"""Create concise revision notes on "{safe_topic}" using ONLY the class chat excerpts below.
- If the excerpts have too little information on "{safe_topic}", reply with exactly: NOT_FOUND
- Otherwise return a JSON array of objects: [{{"point": "...", "excerpts": [1, 2]}}]
- Keep each point short and factual. People appear as "Person 1", "Person 2", etc.

CHAT EXCERPTS:
{context}

JSON:"""

    client = _get_client()
    response = client.models.generate_content(model=GEN_MODEL, contents=prompt)
    text = (response.text or "").strip()
    if "NOT_FOUND" in text:
        return {"found": False, "topic": topic, "notes": [], "message": "I couldn't find enough on this topic in the chat."}

    items = _parse_json_block(text)
    notes = []
    for item in items:
        ex_nums = [int(n) for n in item.get("excerpts", []) if 1 <= int(n) <= len(hits)]
        cited_hits = [hits[n - 1] for n in ex_nums] or hits
        notes.append({
            "point": anon.restore(str(item.get("point", "")).strip()),
            "sources": _sources_for_hits(cited_hits, messages),
        })
    return {"found": True, "topic": topic, "notes": notes}


def generate_flashcards(
    session_id: str,
    topic: str,
    messages: dict,
    anon: Anonymizer,
    k: int = 4,
) -> dict[str, Any]:
    """Generate Q&A flashcards for `topic`, each citing source messages."""
    safe_topic = anon.anonymize(topic)
    hits = retrieve(session_id, safe_topic, k=k)
    if not hits:
        return {"found": False, "topic": topic, "cards": [], "message": "I couldn't find enough on this topic in the chat."}

    context = "\n\n".join(f"[{i}] ({_label(h)})\n{h['text']}" for i, h in enumerate(hits, start=1))
    prompt = f"""Create 3 to 5 study flashcards on "{safe_topic}" using ONLY the class chat excerpts below.
- If the excerpts have too little information on "{safe_topic}", reply with exactly: NOT_FOUND
- Otherwise return a JSON array: [{{"front": "question", "back": "short answer", "excerpts": [1]}}]

CHAT EXCERPTS:
{context}

JSON:"""

    client = _get_client()
    response = client.models.generate_content(model=GEN_MODEL, contents=prompt)
    text = (response.text or "").strip()
    if "NOT_FOUND" in text:
        return {"found": False, "topic": topic, "cards": [], "message": "I couldn't find enough on this topic in the chat."}

    items = _parse_json_block(text)
    cards = []
    for item in items:
        ex_nums = [int(n) for n in item.get("excerpts", []) if 1 <= int(n) <= len(hits)]
        cited_hits = [hits[n - 1] for n in ex_nums] or hits
        cards.append({
            "front": anon.restore(str(item.get("front", "")).strip()),
            "back": anon.restore(str(item.get("back", "")).strip()),
            "sources": _sources_for_hits(cited_hits, messages),
        })
    return {"found": True, "topic": topic, "cards": cards}


def delete_session(session_id: str) -> None:
    """Remove the ChromaDB collection for a session (idempotent)."""
    _SESSION_CHUNKS.pop(session_id, None)
    try:
        chroma.delete_collection(session_id)
    except Exception:
        pass
