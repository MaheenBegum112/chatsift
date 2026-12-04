"""Tests for Phase 6 Study mode: POST /notes, POST /flashcards, refusal, and anonymization."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import main
import rag
from anonymize import Anonymizer
from chat_parser import parse_chat
from chunker import chunk_messages


@pytest.fixture(autouse=True)
def clean_state(monkeypatch, tmp_path):
    main.SESSIONS.clear()
    main.rate_limiter.reset()
    monkeypatch.setenv("METRICS_FILE", str(tmp_path / "metrics.jsonl"))
    yield
    main.SESSIONS.clear()
    main.rate_limiter.reset()


client = TestClient(main.app)


def test_generate_notes_anonymizes_and_cites_sources(monkeypatch):
    raw = "10/11/2026, 11:35 am - Meera: Unit 3 DBMS notes cover 1NF, 2NF, 3NF, and BCNF.\n"
    msgs = parse_chat(raw)
    chunks = chunk_messages(msgs)
    anon = Anonymizer(msgs)
    by_id = {m.id: m for m in msgs}

    prompts = []

    class FakeClient:
        class models:
            @staticmethod
            def generate_content(model, contents):
                prompts.append(contents)
                return SimpleNamespace(
                    text='[{"point": "Person 1 shared Unit 3 DBMS notes on 1NF through BCNF.", "excerpts": [1]}]'
                )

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
                "distance": 0.2,
            }
        ],
    )

    res = rag.generate_notes("s1", "DBMS Unit 3", by_id, anon)
    assert "Meera" not in prompts[0]
    assert res["found"] is True
    assert "Meera" in res["notes"][0]["point"]
    assert res["notes"][0]["sources"][0]["sender"] == "Meera"


def test_notes_and_flashcards_endpoints_and_refusal(monkeypatch):
    def fake_add_chat(session_id, chunks, anon, on_progress=None):
        if on_progress:
            on_progress(len(chunks), len(chunks))

    monkeypatch.setattr(rag, "add_chat", fake_add_chat)
    monkeypatch.setattr(rag, "delete_session", lambda sid: None)

    up = client.post(
        "/upload",
        files={"file": ("chat.txt", b"10/11/2026, 11:35 am - Meera: Unit 3 DBMS notes.\n", "text/plain")},
        data={"consent": "true"},
    )
    sid = up.json()["session_id"]

    monkeypatch.setattr(
        rag,
        "generate_notes",
        lambda s, t, m, a: (
            {"found": False, "topic": t, "notes": [], "message": "I couldn't find enough on this topic in the chat."}
            if "quantum" in t.lower()
            else {"found": True, "topic": t, "notes": [{"point": "Unit 3 covers BCNF.", "sources": []}]}
        ),
    )
    monkeypatch.setattr(
        rag,
        "generate_flashcards",
        lambda s, t, m, a: {"found": True, "topic": t, "cards": [{"front": "What is BCNF?", "back": "Boyce-Codd Normal Form", "sources": []}]},
    )

    ok_notes = client.post("/notes", json={"session_id": sid, "topic": "DBMS"})
    assert ok_notes.status_code == 200
    assert ok_notes.json()["found"] is True

    refused = client.post("/notes", json={"session_id": sid, "topic": "Quantum Physics"})
    assert refused.status_code == 200
    assert refused.json()["found"] is False

    cards = client.post("/flashcards", json={"session_id": sid, "topic": "DBMS"})
    assert cards.status_code == 200
    assert cards.json()["cards"][0]["front"] == "What is BCNF?"
