"""Phase 4 [OWNER-WRITES]: Failing tests defining the 4 retrieval quality experiments."""
from __future__ import annotations

from datetime import datetime, timedelta

from chat_parser import parse_chat
from experiments import (
    chunk_with_config,
    expand_with_neighbors,
    hybrid_search,
    order_chunks_chronologically,
)
from retrieval_config import RetrievalConfig


def _chunk(idx: int, minutes_offset: int, text: str) -> dict:
    t = datetime(2026, 11, 10, 9, 0) + timedelta(minutes=minutes_offset)
    return {"id": f"chunk-{idx}", "text": text, "message_ids": [idx], "start": t, "end": t}


def test_4a_order_chunks_chronologically():
    c_new = _chunk(2, 120, "later correction")
    c_old = _chunk(0, 0, "earlier guess")
    c_mid = _chunk(1, 60, "middle note")
    ordered = order_chunks_chronologically([c_new, c_old, c_mid])
    assert [c["id"] for c in ordered] == ["chunk-0", "chunk-1", "chunk-2"]


def test_4b_expand_with_neighbors_adds_following_chunk_without_duplicates():
    c0 = _chunk(0, 0, "when is quiz?")
    c1 = _chunk(1, 5, "quiz is Wednesday")
    c2 = _chunk(2, 10, "room 308")
    expanded = expand_with_neighbors([c0, c1], [c0, c1, c2], neighbor_chunks=1)
    assert [c["id"] for c in expanded] == ["chunk-0", "chunk-1", "chunk-2"]


def test_4c_hybrid_search_rrf_combines_bm25_and_vector():
    c0 = _chunk(0, 0, "DBMS assignment due Friday")
    c1 = _chunk(1, 10, "CN mid-sem room 308")
    c2 = _chunk(2, 20, "OS lab viva Monday")
    all_chunks = [c0, c1, c2]
    vector_hits = [c1, c0]  # vector ranked c1 first, c0 second

    res = hybrid_search("DBMS assignment", vector_hits, all_chunks, k=2, retrieval_mode="hybrid")
    assert len(res) == 2
    assert res[0]["id"] == "chunk-0"  # BM25 strong match + vector #2 should win RRF

    bm25_only = hybrid_search("viva", vector_hits, all_chunks, k=1, retrieval_mode="bm25")
    assert bm25_only[0]["id"] == "chunk-2"


def test_4d_chunk_with_config_respects_noise_filter_flag():
    raw = (
        "10/11/2026, 9:00 am - Asha: ok\n"
        "10/11/2026, 9:01 am - Ravi: DBMS exam on 27 Nov\n"
    )
    msgs = parse_chat(raw)
    with_filter = chunk_with_config(msgs, RetrievalConfig(use_noise_filter=True))
    without_filter = chunk_with_config(msgs, RetrievalConfig(use_noise_filter=False))
    assert "ok" not in with_filter[0]["text"]
    assert "ok" in without_filter[0]["text"]
