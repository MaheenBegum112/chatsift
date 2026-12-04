"""Tests for Phase 2 hardening and safe observability."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

import main
import rag


@pytest.fixture(autouse=True)
def reset_state(monkeypatch, tmp_path):
    main.SESSIONS.clear()
    main.rate_limiter.reset()
    metrics_file = tmp_path / "metrics.jsonl"
    monkeypatch.setenv("METRICS_FILE", str(metrics_file))
    yield metrics_file
    main.SESSIONS.clear()
    main.rate_limiter.reset()


client = TestClient(main.app, raise_server_exceptions=False)


def test_parse_allowed_origins():
    assert main.parse_allowed_origins("https://a.com, https://b.com , ") == [
        "https://a.com",
        "https://b.com",
    ]


def test_upload_rejects_binary_or_invalid_utf8_and_empty_file():
    bad_utf8 = client.post(
        "/upload",
        files={"file": ("chat.txt", b"\xff\xfe\x00\x00", "text/plain")},
        data={"consent": "true"},
    )
    assert bad_utf8.status_code == 400
    assert "UTF-8" in bad_utf8.json()["detail"]

    empty = client.post(
        "/upload",
        files={"file": ("chat.txt", b"   \n ", "text/plain")},
        data={"consent": "true"},
    )
    assert empty.status_code == 400


def test_question_length_cap(monkeypatch):
    monkeypatch.setattr(main, "MAX_QUESTION_CHARS", 20)
    res = client.post("/ask", json={"session_id": "any", "question": "x" * 21})
    assert res.status_code == 400
    assert "too long" in res.json()["detail"].lower()


def test_per_ip_rate_limiting(monkeypatch):
    monkeypatch.setattr(main.rate_limiter, "limit_per_minute", 2)
    # First 2 requests pass rate limit (404 because session doesn't exist)
    assert client.post("/ask", json={"session_id": "s1", "question": "hi"}).status_code == 404
    assert client.post("/ask", json={"session_id": "s1", "question": "hi"}).status_code == 404
    # 3rd request in same minute is rate-limited
    limited = client.post("/ask", json={"session_id": "s1", "question": "hi"})
    assert limited.status_code == 429


def test_unhandled_exception_returns_clean_500_without_traceback(monkeypatch):
    def boom():
        raise RuntimeError("secret internal stack detail")

    monkeypatch.setattr(main, "cleanup_expired_sessions", boom)
    res = client.get("/health")
    assert res.status_code == 500
    assert res.json() == {"detail": "Internal server error. Please try again."}
    assert "secret internal stack detail" not in res.text


def test_metrics_jsonl_records_safe_metadata_never_chat_text(reset_state, monkeypatch):
    metrics_file = reset_state
    secret_question = "SECRET_QUESTION_TEXT_DO_NOT_LOG"
    secret_answer = "SECRET_ANSWER_TEXT_DO_NOT_LOG"

    def fake_add_chat(session_id, chunks, anon, on_progress=None):
        if on_progress:
            on_progress(len(chunks), len(chunks))

    def fake_answer(session_id, question, messages, anon, k=4, max_sources=20):
        rag._last_rag_metrics.set({"chunks_retrieved": 2, "tokens": {"prompt": 10, "output": 5, "total": 15}})
        return {"answer": secret_answer, "found": True, "sources": []}

    monkeypatch.setattr(rag, "add_chat", fake_add_chat)
    monkeypatch.setattr(rag, "answer", fake_answer)
    monkeypatch.setattr(rag, "delete_session", lambda sid: None)

    up = client.post(
        "/upload",
        files={"file": ("chat.txt", b"18/11/2026, 9:00 pm - Asha: SECRET_CHAT_BODY\n", "text/plain")},
        data={"consent": "true"},
    )
    sid = up.json()["session_id"]
    ask = client.post("/ask", json={"session_id": sid, "question": secret_question})
    assert ask.status_code == 200

    raw_metrics = metrics_file.read_text(encoding="utf-8")
    assert secret_question not in raw_metrics
    assert secret_answer not in raw_metrics
    assert "SECRET_CHAT_BODY" not in raw_metrics

    lines = [json.loads(line) for line in raw_metrics.splitlines() if line.strip()]
    ask_entries = [l for l in lines if l["endpoint"] == "/ask"]
    assert len(ask_entries) == 1
    assert ask_entries[0]["status_code"] == 200
    assert ask_entries[0]["chunks_retrieved"] == 2
    assert ask_entries[0]["tokens"] == {"prompt": 10, "output": 5, "total": 15}
