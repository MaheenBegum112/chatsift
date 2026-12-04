"""Calibrate CONFIDENCE_THRESHOLD from Group 1 (easy facts) vs Group 3 (not in chat) distances.

Usage:
    python scripts/calibrate_confidence.py sample_data/fake_class_chat.txt sample_data/questions_sample.csv
"""
from __future__ import annotations

import argparse
import csv
import statistics
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

import rag  # noqa: E402
from anonymize import Anonymizer  # noqa: E402
from chat_parser import parse_chat  # noqa: E402
from chunker import chunk_messages  # noqa: E402
from retrieval_config import RetrievalConfig  # noqa: E402


def suggest_threshold(group1_dists: list[float], group3_dists: list[float]) -> float | None:
    """Suggest midpoint between median Group 1 distance and median Group 3 distance."""
    if not group1_dists or not group3_dists:
        return None
    return (statistics.median(group1_dists) + statistics.median(group3_dists)) / 2.0


def main() -> None:
    parser = argparse.ArgumentParser(description="Suggest CONFIDENCE_THRESHOLD from Group 1 vs Group 3 distances.")
    parser.add_argument("chat")
    parser.add_argument("questions")
    parser.add_argument("--no-cache", action="store_true")
    args = parser.parse_args()

    cfg = RetrievalConfig.from_env()
    messages = parse_chat(Path(args.chat).read_text(encoding="utf-8", errors="replace"))
    chunks = chunk_messages(messages, gap_minutes=cfg.gap_minutes, max_messages=cfg.max_messages)
    anon = Anonymizer(messages)

    sid = f"cal-{uuid.uuid4()}"
    rag.add_chat(sid, chunks, anon, use_cache=not args.no_cache)
    g1, g3 = [], []
    try:
        with Path(args.questions).open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                grp = str(row["group"]).strip()
                if grp not in {"1", "3"}:
                    continue
                hits = rag.retrieve(sid, anon.anonymize(row["question"]), k=cfg.k)
                if not hits:
                    continue
                best = min(float(h["distance"]) for h in hits)
                (g1 if grp == "1" else g3).append(best)
    finally:
        rag.delete_session(sid)

    print(f"Group 1 distances (n={len(g1)}): {g1}")
    print(f"Group 3 distances (n={len(g3)}): {g3}")
    suggested = suggest_threshold(g1, g3)
    if suggested is None:
        print("Need at least one Group 1 and one Group 3 question to suggest a threshold.")
    else:
        print(f"Suggested CONFIDENCE_THRESHOLD={suggested:.4f}")


if __name__ == "__main__":
    main()
