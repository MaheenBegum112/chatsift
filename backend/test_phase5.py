"""Tests for Phase 5 trust features: debug info, calibrated confidence flag, and POST /feedback."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import main
import rag
from anonymize import Anonymizer
from chat_parser import parse_chat
from chunker import chunk_messages


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    monkeypatch.setenv("FEEDBACK_FILE", str(tmp_path / "feedback.jsonl"))
    monkeypatch.setenv("METRICS_FILE", str(tmp_path / "metrics.jsonl"))
    yield tmp_path


client = TestClient(main.app)


def test_answer_includes_debug_and_calibrated_confidence_flag(monkeypatch):
    raw = "18/11/2026, 9:00 pm - Asha: DBMS assignment due Saturday 22 Nov.\n"
    msgs = parse_chat(raw)
    chunks = chunk_messages(msgs)
    anon = Anonymizer(msgs)
    by_id = {m.id: m for m in msgs}

    class FakeClient:
        class models:
            @staticmethod
            def generate_content(model, contents):
                return SimpleNamespace(text="Person 1 said DBMS assignment is due Saturday 22 Nov [1].")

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
                "distance": 0.72,
            }
        ],
    )

    # Default: CONFIDENCE_THRESHOLD=off -> no low_confidence key
    monkeypatch.setenv("CONFIDENCE_THRESHOLD", "off")
    res_off = rag.answer("s1", "When is DBMS due?", by_id, anon)
    assert "low_confidence" not in res_off
    assert "debug" in res_off
    assert res_off["debug"]["chunks"][0]["distance"] == 0.72
    assert "Asha" not in res_off["debug"]["chunks"][0]["anonymized_text"]

    # Calibrated threshold 0.50 -> distance 0.72 > 0.50 => low_confidence=True
    monkeypatch.setenv("CONFIDENCE_THRESHOLD", "0.50")
    res_low = rag.answer("s1", "When is DBMS due?", by_id, anon)
    assert res_low["low_confidence"] is True


def test_feedback_endpoint_stores_only_rating_comment_and_timestamp(clean_env):
    tmp_path = clean_env
    res = client.post(
        "/feedback",
        json={"session_id": "secret-session-123", "rating": "down", "comment": "Missed the latest update"},
    )
    assert res.status_code == 200
    assert res.json() == {"saved": True}

    fb_text = (tmp_path / "feedback.jsonl").read_text(encoding="utf-8")
    assert "secret-session-123" not in fb_text
    entry = json.loads(fb_text.strip())
    assert entry["rating"] == "down"
    assert entry["comment"] == "Missed the latest update"
    assert "timestamp" in entry

    bad = client.post("/feedback", json={"session_id": "s1", "rating": "invalid"})
    assert bad.status_code == 422
