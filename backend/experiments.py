from __future__ import annotations

import re

from typing import Any

from chat_parser import Message
from retrieval_config import RetrievalConfig
from datetime import timedelta
from chunker import chunk_messages


RRF_K = 60  # the usual constant for Reciprocal Rank Fusion


def order_chunks_chronologically(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """4a) Return retrieved chunks ordered oldest-to-newest by their `start` timestamp."""
    # sorted() makes a NEW list and is stable, so chunks with equal times keep their order.
    return sorted(hits, key=lambda h: h["start"])


def expand_with_neighbors(
    hits: list[dict[str, Any]],
    all_chunks: list[dict[str, Any]],
    neighbor_chunks: int = 1,
) -> list[dict[str, Any]]:
    """4b) For each hit, also include up to `neighbor_chunks` chunks that follow it in `all_chunks` (no duplicates)."""
    if neighbor_chunks <= 0:
        return list(hits)

    position = {chunk["id"]: i for i, chunk in enumerate(all_chunks)}
    hit_by_id = {hit["id"]: hit for hit in hits}   # a hit keeps its own dict (it may carry a distance)

    result: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(chunk: dict[str, Any]) -> None:
        if chunk["id"] not in seen:
            seen.add(chunk["id"])
            result.append(chunk)

    for hit in hits:
        add(hit)
        start = position.get(hit["id"])
        if start is None:                           # unknown chunk: nothing follows it
            continue
        for following in all_chunks[start + 1 : start + 1 + neighbor_chunks]:
            add(hit_by_id.get(following["id"], following))
    return result


def _tokens(text: str) -> list[str]:
    """Lowercase words only. No stemming, so Hinglish words work the same way."""
    return re.findall(r"\w+", text.lower())


def _bm25_ranking(question: str, all_chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """All chunks that share at least one word with the question, best keyword match first."""
    try:
        from rank_bm25 import BM25Okapi   # imported here so the app still runs without the package
    except ImportError as e:
        raise ImportError("BM25 search needs the rank-bm25 package: pip install rank-bm25") from e

    query = _tokens(question)
    corpus = [_tokens(chunk["text"]) for chunk in all_chunks]
    if not query or not any(corpus):
        return []

    scores = BM25Okapi(corpus).get_scores(query)
    order = sorted(range(len(all_chunks)), key=lambda i: (-scores[i], i))
    return [all_chunks[i] for i in order if scores[i] > 0]   # a score of 0 means no word matched


def hybrid_search(
    question: str,
    vector_hits: list[dict[str, Any]],
    all_chunks: list[dict[str, Any]],
    k: int = 4,
    retrieval_mode: str = "hybrid",
) -> list[dict[str, Any]]:
    """4c) Combine vector_hits and BM25Okapi over all_chunks using Reciprocal Rank Fusion (RRF).

    Modes:
      - 'vector': return top-k vector_hits
      - 'bm25': return top-k BM25 hits
      - 'hybrid': fuse both rankings with score = sum(1 / (60 + rank)) and return top-k
    """
    if retrieval_mode not in ("vector", "bm25", "hybrid"):
        raise ValueError(f"retrieval_mode must be vector, bm25 or hybrid (got {retrieval_mode!r})")

    if retrieval_mode == "vector":
        return vector_hits[:k]

    bm25_hits = _bm25_ranking(question, all_chunks)
    if retrieval_mode == "bm25":
        return bm25_hits[:k]

    # hybrid: every list gives each chunk 1 / (60 + rank) points (rank 1 = best); points add up.
    points: dict[str, float] = {}
    chunk_by_id: dict[str, dict[str, Any]] = {}
    for ranking in (vector_hits, bm25_hits):
        for rank, chunk in enumerate(ranking, start=1):
            points[chunk["id"]] = points.get(chunk["id"], 0.0) + 1.0 / (RRF_K + rank)
            chunk_by_id.setdefault(chunk["id"], chunk)   # keep the first dict (vector hits carry a distance)

    best_first = sorted(points, key=lambda cid: points[cid], reverse=True)
    return [chunk_by_id[cid] for cid in best_first[:k]]


def _make_chunk(n: int, msgs: list[Message]) -> dict[str, Any]:
    return {
        "id": f"chunk-{n}",
        "text": "\n".join(f"{m.sender}: {m.text}" for m in msgs),
        "message_ids": [m.id for m in msgs],
        "start": msgs[0].timestamp,
        "end": msgs[-1].timestamp,
    }


def chunk_with_config(messages: list[Message], config: RetrievalConfig) -> list[dict[str, Any]]:
    """4d) Chunk messages respecting config.use_noise_filter, config.gap_minutes, and config.max_messages."""
    if config.use_noise_filter:
        # Same code path as the real app, so the default behaviour is identical.
        return chunk_messages(messages, gap_minutes=config.gap_minutes, max_messages=config.max_messages)

    # Filter OFF: keep "ok", emoji, media and deleted placeholders, so you can measure what filtering gains.
    # System lines still go, because they have no sender to print in the chunk text.
    kept = [m for m in messages if not m.is_system]

    chunks: list[dict[str, Any]] = []
    current: list[Message] = []
    for msg in kept:
        if current:
            gap = msg.timestamp - current[-1].timestamp
            if gap > timedelta(minutes=config.gap_minutes) or len(current) >= config.max_messages:
                chunks.append(_make_chunk(len(chunks), current))
                current = []
        current.append(msg)
    if current:
        chunks.append(_make_chunk(len(chunks), current))
    return chunks