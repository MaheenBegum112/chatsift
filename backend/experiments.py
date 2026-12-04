"""Phase 4 [OWNER-WRITES]: Retrieval quality experiment scaffolds.

Implement each function below, then run:
    pytest test_phase4.py -v
"""
from __future__ import annotations

import re
from typing import Any

from chat_parser import Message
from retrieval_config import RetrievalConfig


def order_chunks_chronologically(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """4a) Return retrieved chunks ordered oldest-to-newest by their `start` timestamp."""
    raise NotImplementedError("TODO (4a): implement order_chunks_chronologically")


def expand_with_neighbors(
    hits: list[dict[str, Any]],
    all_chunks: list[dict[str, Any]],
    neighbor_chunks: int = 1,
) -> list[dict[str, Any]]:
    """4b) For each hit, also include up to `neighbor_chunks` chunks that follow it in `all_chunks` (no duplicates)."""
    raise NotImplementedError("TODO (4b): implement expand_with_neighbors")


def tokenize_simple(text: str) -> list[str]:
    """Lowercase \\w+ tokenizer (no stemming, so Hinglish words stay intact)."""
    return re.findall(r"\w+", text.lower())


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
    raise NotImplementedError("TODO (4c): implement hybrid_search")


def chunk_with_config(messages: list[Message], config: RetrievalConfig) -> list[dict[str, Any]]:
    """4d) Chunk messages respecting config.use_noise_filter, config.gap_minutes, and config.max_messages."""
    raise NotImplementedError("TODO (4d): implement chunk_with_config")
