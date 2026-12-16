"""Tests for rag.py rate limiting, retry on 429, 404 model hints, and anonymization."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

import rag
from anonymize import Anonymizer
from chat_parser import parse_chat
from chunker import chunk_messages


def test_embed_retries_on_429_and_reports_progress(monkeypatch):
    rag._embed_window.clear()
    monkeypatch.setattr(rag, "EMBED_MODEL", "gemini-embedding-001")
    calls = {"n": 0}
    sleeps = []

    class FakeClient:
        class models:
            @staticmethod
            def embed_content(model, contents):
                calls["n"] += 1
                if calls["n"] == 1:
                    raise RuntimeError("429 RESOURCE_EXHAUSTED: rate limit exceeded")
                return SimpleNamespace(
                    embeddings=[SimpleNamespace(values=[0.1, 0.2, 0.3]) for _ in contents]
                )

    monkeypatch.setattr(rag, "_get_client", lambda: FakeClient())
    monkeypatch.setattr(rag.time, "sleep", lambda s: sleeps.append(s))

    progress = []
    vectors = rag.embed(
        ["chunk one", "chunk two"],
        batch_size=10,
        on_progress=lambda d, t: progress.append((d, t)),
        use_cache=False,
    )
    assert len(vectors) == 2
    assert calls["n"] == 2
    assert sleeps == [2]
    assert progress == [(2, 2)]


def test_embed_404_gives_helpful_model_hint(monkeypatch):
    rag._embed_window.clear()

    class FakeClient:
        class models:
            @staticmethod
            def embed_content(model, contents):
                raise RuntimeError("404 NOT_FOUND: models/missing-model is not found")

    monkeypatch.setattr(rag, "_get_client", lambda: FakeClient())
    with pytest.raises(RuntimeError, match="EMBED_MODEL"):
        rag.embed(["hello"], use_cache=False)


def test_embedding_2_requests_one_vector_per_text(monkeypatch):
    rag._embed_window.clear()
    monkeypatch.setattr(rag, "EMBED_MODEL", "gemini-embedding-2")
    calls = []

    class FakeClient:
        class models:
            @staticmethod
            def embed_content(model, contents):
                calls.append((model, contents))
                return SimpleNamespace(
                    embeddings=[SimpleNamespace(values=[float(len(contents)), 1.0])]
                )

    monkeypatch.setattr(rag, "_get_client", lambda: FakeClient())
    vectors = rag.embed(["first text", "second text"], use_cache=False)

    assert calls == [
        ("gemini-embedding-2", "first text"),
        ("gemini-embedding-2", "second text"),
    ]
    assert vectors == [[10.0, 1.0], [11.0, 1.0]]


def test_embedding_quota_waits_for_token_window(monkeypatch):
    rag._embed_window.clear()
    monkeypatch.setattr(rag, "EMBED_PER_MINUTE", 90)
    monkeypatch.setattr(rag, "EMBED_TOKENS_PER_MINUTE", 10)
    monkeypatch.setattr(rag.time, "monotonic", lambda: 100.0)
    sleeps = []

    def fake_sleep(seconds):
        sleeps.append(seconds)
        rag._embed_window.clear()

    monkeypatch.setattr(rag.time, "sleep", fake_sleep)
    rag._embed_window.append((50.0, 1, 8))

    rag._wait_for_embed_quota(5)

    assert sleeps == [10.05]
    assert rag._embed_window[-1][1:] == (1, 5)


def test_rate_limit_retry_delay_uses_provider_hint():
    exc = RuntimeError("429 RESOURCE_EXHAUSTED retryDelay: '19s'")

    assert rag._rate_limit_retry_delay(exc, 0) == 19
    assert rag._rate_limit_retry_delay(RuntimeError("429"), 2) == 8


def test_answer_anonymizes_before_gemini_and_restores_names(monkeypatch):
    raw = (
        "18/11/2026, 9:00 pm - Asha: DBMS assignment is due Saturday 22 Nov.\n"
        "18/11/2026, 9:05 pm - Ravi: Contact 98765 43210 if stuck.\n"
    )
    msgs = parse_chat(raw)
    chunks = chunk_messages(msgs)
    anon = Anonymizer(msgs)
    by_id = {m.id: m for m in msgs}

    seen_prompts = []

    class FakeClient:
        class models:
            @staticmethod
            def generate_content(model, contents):
                seen_prompts.append(contents)
                return SimpleNamespace(text="Person 1 said the DBMS assignment is due Saturday 22 Nov [1].")

    monkeypatch.setattr(rag, "_get_client", lambda: FakeClient())
    monkeypatch.setattr(
        rag,
        "retrieve",
        lambda sid, q, k=4: [
            {
                "text": anon.anonymize(chunks[0]["text"]),
                "message_ids": chunks[0]["message_ids"],
                "start": chunks[0]["start"],
                "end": chunks[0]["end"],
                "distance": 0.1,
            }
        ],
    )

    res = rag.answer("s1", "What did Asha say?", by_id, anon)
    assert len(seen_prompts) == 1
    assert "Asha" not in seen_prompts[0]
    assert "98765 43210" not in seen_prompts[0]
    assert "Asha" in res["answer"]
    assert res["found"] is True
    assert res["sources"][0]["sender"] == "Asha"


def test_generate_404_gives_helpful_gen_model_hint(monkeypatch):
    anon = Anonymizer([])

    class FakeClient:
        class models:
            @staticmethod
            def generate_content(model, contents):
                raise RuntimeError("404 NOT_FOUND: model not found")

    monkeypatch.setattr(rag, "_get_client", lambda: FakeClient())
    monkeypatch.setattr(rag, "retrieve", lambda sid, q, k=4: [])

    with pytest.raises(RuntimeError, match="GEN_MODEL"):
        rag.answer("s1", "Anything?", {}, anon)
