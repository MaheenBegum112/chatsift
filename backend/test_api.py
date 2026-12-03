"""Tests for FastAPI endpoints and session lifecycle using a mocked rag module."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import main
import rag

SAMPLE_CHAT = (
    "18/11/2026, 9:00 pm - Asha: DBMS assignment is due on Friday 22 Nov.\n"
    "18/11/2026, 9:05 pm - Ravi: Sir confirmed no extension.\n"
    "18/11/2026, 9:06 pm - Priya: ok thanks\n"
)


@pytest.fixture(autouse=True)
def clean_sessions():
    main.SESSIONS.clear()
    yield
    main.SESSIONS.clear()


@pytest.fixture
def mock_rag(monkeypatch):
    """Replace Gemini/Chroma calls in rag with fast in-memory fakes."""
    store: dict[str, dict] = {}

    def fake_add_chat(session_id, chunks, anon, on_progress=None):
        total = len(chunks)
        for idx, _ in enumerate(chunks, start=1):
            if on_progress:
                on_progress(idx, total)
        store[session_id] = {"chunks": chunks, "anon": anon}

    def fake_answer(session_id, question, messages, anon, k=4, max_sources=20):
        q = question.lower()
        if "dbms" in q or "assignment" in q:
            first_msg = next(iter(messages.values()))
            return {
                "answer": "The DBMS assignment is due on Friday 22 Nov.",
                "found": True,
                "sources": [
                    {
                        "sender": first_msg.sender,
                        "time": f"{first_msg.timestamp:%d %b %Y, %H:%M}",
                        "text": first_msg.text,
                    }
                ],
            }
        return {"answer": "I couldn't find this in the chat.", "found": False, "sources": []}

    def fake_delete(session_id):
        store.pop(session_id, None)

    monkeypatch.setattr(rag, "add_chat", fake_add_chat)
    monkeypatch.setattr(rag, "answer", fake_answer)
    monkeypatch.setattr(rag, "delete_session", fake_delete)
    return store


client = TestClient(main.app)


def test_health():
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


def test_upload_status_ask_found_not_found_and_delete(mock_rag):
    res = client.post(
        "/upload",
        files={"file": ("chat.txt", SAMPLE_CHAT.encode("utf-8"), "text/plain")},
        data={"consent": "true"},
    )
    assert res.status_code == 200
    body = res.json()
    sid = body["session_id"]
    assert body["messages"] == 3
    assert body["chunks"] == 1
    assert body["status"] == "processing"

    status_res = client.get(f"/status/{sid}")
    assert status_res.status_code == 200
    assert status_res.json() == {"status": "ready", "done": 1, "total": 1}

    ask_found = client.post("/ask", json={"session_id": sid, "question": "When is DBMS assignment due?"})
    assert ask_found.status_code == 200
    data = ask_found.json()
    assert data["found"] is True
    assert "Friday 22 Nov" in data["answer"]
    assert len(data["sources"]) == 1
    assert data["sources"][0]["sender"] == "Asha"

    ask_missing = client.post("/ask", json={"session_id": sid, "question": "What is the canteen menu?"})
    assert ask_missing.status_code == 200
    assert ask_missing.json() == {
        "answer": "I couldn't find this in the chat.",
        "found": False,
        "sources": [],
    }

    del_res = client.delete(f"/data/{sid}")
    assert del_res.status_code == 200
    assert del_res.json() == {"deleted": True}
    assert sid not in mock_rag

    # Delete is idempotent
    del_again = client.delete(f"/data/{sid}")
    assert del_again.status_code == 200
    assert del_again.json() == {"deleted": True}

    # Asking after delete returns 404
    after_del = client.post("/ask", json={"session_id": sid, "question": "hello?"})
    assert after_del.status_code == 404


def test_ask_before_ready_returns_409(monkeypatch, mock_rag):
    # Prevent background task from running automatically so we can test the "processing" window
    monkeypatch.setattr(main, "_process_upload", lambda *args, **kwargs: None)

    res = client.post(
        "/upload",
        files={"file": ("chat.txt", SAMPLE_CHAT.encode("utf-8"), "text/plain")},
        data={"consent": "true"},
    )
    assert res.status_code == 200
    sid = res.json()["session_id"]

    status_res = client.get(f"/status/{sid}")
    assert status_res.status_code == 200
    assert status_res.json()["status"] == "processing"

    ask_res = client.post("/ask", json={"session_id": sid, "question": "When is DBMS due?"})
    assert ask_res.status_code == 409


def test_ask_and_status_unknown_session_return_404(mock_rag):
    assert client.get("/status/does-not-exist").status_code == 404
    assert client.post("/ask", json={"session_id": "does-not-exist", "question": "hi"}).status_code == 404


def test_upload_validation_errors(mock_rag):
    # Wrong file type
    bad_ext = client.post(
        "/upload",
        files={"file": ("notes.pdf", b"%PDF-1.4", "application/pdf")},
        data={"consent": "true"},
    )
    assert bad_ext.status_code == 400

    # Missing consent
    no_consent = client.post(
        "/upload",
        files={"file": ("chat.txt", SAMPLE_CHAT.encode("utf-8"), "text/plain")},
        data={"consent": "false"},
    )
    assert no_consent.status_code == 400

    # Oversized file (> 10 MB)
    too_big = b"a" * (main.MAX_BYTES + 1)
    big_res = client.post(
        "/upload",
        files={"file": ("chat.txt", too_big, "text/plain")},
        data={"consent": "true"},
    )
    assert big_res.status_code == 400


def test_session_expiry_deletes_session_and_collection(monkeypatch, mock_rag):
    res = client.post(
        "/upload",
        files={"file": ("chat.txt", SAMPLE_CHAT.encode("utf-8"), "text/plain")},
        data={"consent": "true"},
    )
    sid = res.json()["session_id"]
    assert sid in mock_rag

    # Simulate elapsed time past SESSION_TTL_MINUTES
    monkeypatch.setattr(main, "SESSION_TTL_MINUTES", 1.0)
    main.SESSIONS[sid]["last_accessed"] -= 120.0

    status_res = client.get(f"/status/{sid}")
    assert status_res.status_code == 404
    assert sid not in main.SESSIONS
    assert sid not in mock_rag


def test_background_error_marks_session_error(monkeypatch):
    def failing_add_chat(session_id, chunks, anon, on_progress=None):
        raise RuntimeError("Embedding model 'bad-model' was not found (404).")

    deleted_calls = []
    monkeypatch.setattr(rag, "add_chat", failing_add_chat)
    monkeypatch.setattr(rag, "delete_session", lambda sid: deleted_calls.append(sid))

    res = client.post(
        "/upload",
        files={"file": ("chat.txt", SAMPLE_CHAT.encode("utf-8"), "text/plain")},
        data={"consent": "true"},
    )
    sid = res.json()["session_id"]

    status_res = client.get(f"/status/{sid}")
    assert status_res.status_code == 200
    assert status_res.json()["status"] == "error"
    assert "404" in status_res.json()["error"]
    assert sid in deleted_calls

    ask_res = client.post("/ask", json={"session_id": sid, "question": "test"})
    assert ask_res.status_code == 502
