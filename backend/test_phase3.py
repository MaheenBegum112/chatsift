"""Tests for Phase 3: embedding cache, RetrievalConfig, and retrieval_eval."""
from __future__ import annotations

from types import SimpleNamespace

import rag
import retrieval_eval
from retrieval_config import RetrievalConfig


def test_embedding_disk_cache_avoids_repeat_api_calls(monkeypatch, tmp_path):
    rag._embed_window.clear()
    monkeypatch.setattr(rag, "EMBED_MODEL", "gemini-embedding-001")
    monkeypatch.setattr(rag, "EMBED_CACHE_DIR", str(tmp_path / "cache"))
    calls = {"n": 0}

    class FakeClient:
        class models:
            @staticmethod
            def embed_content(model, contents):
                calls["n"] += 1
                return SimpleNamespace(
                    embeddings=[SimpleNamespace(values=[float(len(t)), 1.0]) for t in contents]
                )

    monkeypatch.setattr(rag, "_get_client", lambda: FakeClient())

    v1 = rag.embed(["hello world", "second chunk"], use_cache=True)
    assert calls["n"] == 1
    assert len(v1) == 2

    # Second call with same texts should hit disk cache (0 new API calls)
    v2 = rag.embed(["hello world", "second chunk"], use_cache=True)
    assert calls["n"] == 1
    assert v2 == v1

    # use_cache=False bypasses cache
    v3 = rag.embed(["hello world"], use_cache=False)
    assert calls["n"] == 2
    assert v3 == [v1[0]]


def test_retrieval_config_defaults_and_overrides(tmp_path):
    cfg = RetrievalConfig()
    assert cfg.gap_minutes == 30
    assert cfg.max_messages == 20
    assert cfg.k == 4
    assert cfg.use_noise_filter is True
    assert cfg.order_chronologically is False
    assert cfg.neighbor_chunks == 0
    assert cfg.retrieval_mode == "vector"

    cfg_path = tmp_path / "cfg.json"
    cfg_path.write_text('{"k": 6, "gap_minutes": 45}', encoding="utf-8")
    loaded = RetrievalConfig.from_json(cfg_path).with_overrides(max_messages=15)
    assert loaded.k == 6
    assert loaded.gap_minutes == 45
    assert loaded.max_messages == 15


def test_retrieval_eval_hit_at_k_and_mrr_without_generation(monkeypatch):
    assert retrieval_eval.parse_expected_ids("15; 24;") == {15, 24}
    assert retrieval_eval.parse_expected_ids("") == set()

    hits = [{"message_ids": [1, 2]}, {"message_ids": [15, 16]}]
    assert retrieval_eval.score_retrieval_row(hits, {15}) == (1, 0.5)
    assert retrieval_eval.score_retrieval_row(hits, {99}) == (0, 0.0)

    monkeypatch.setattr(rag, "add_chat", lambda sid, chunks, anon, use_cache=True: None)
    monkeypatch.setattr(rag, "delete_session", lambda sid: None)
    monkeypatch.setattr(
        rag,
        "retrieve",
        lambda sid, q, k=4, config=None: [{"message_ids": [15]}] if "unit 3" in q.lower() else [{"message_ids": [1]}],
    )
    # Ensure answer() is never called
    monkeypatch.setattr(rag, "answer", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("answer() must not be called")))

    df = retrieval_eval.evaluate_retrieval(
        "../sample_data/fake_class_chat.txt",
        "../sample_data/questions_sample.csv",
        RetrievalConfig(k=4),
        use_cache=False,
    )
    assert not df.empty
    assert df.loc[df["id"] == "S1", "hit"].iloc[0] == 1
    assert df.loc[df["id"] == "S1", "rr"].iloc[0] == 1.0
