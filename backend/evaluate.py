"""Chatsift step 5: run test questions through the pipeline and save answers for manual scoring.

Usage:
    python evaluate.py ../sample_data/fake_class_chat.txt ../sample_data/questions_sample.csv --chunking conversation
    python evaluate.py chat.txt questions.csv --k 4 --gap-minutes 30 --max-messages 20 --no-cache
"""
from __future__ import annotations

import argparse
import csv
import json
import time
import uuid

import pandas as pd

import rag
from anonymize import Anonymizer
from chat_parser import parse_chat
from chunker import _make_chunk
from experiments import chunk_with_config
from retrieval_config import RetrievalConfig


def chunk_fixed(messages, size: int = 5) -> list[dict]:
    """Baseline: every `size` messages become one chunk. No noise filter, no time gaps."""
    real = [m for m in messages if not m.is_system]
    return [_make_chunk(i // size, real[i:i + size]) for i in range(0, len(real), size)]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("chat")
    parser.add_argument("questions")
    parser.add_argument("--chunking", choices=["conversation", "fixed"], default="conversation")
    parser.add_argument("--k", type=int, default=None)
    parser.add_argument("--gap-minutes", type=int, default=None)
    parser.add_argument("--max-messages", type=int, default=None)
    parser.add_argument("--config", default=None, help="Path to JSON RetrievalConfig file")
    parser.add_argument("--no-cache", action="store_true", help="Disable disk embedding cache")
    args = parser.parse_args()

    base = RetrievalConfig.from_json(args.config) if args.config else RetrievalConfig.from_env()
    cfg = base.with_overrides(k=args.k, gap_minutes=args.gap_minutes, max_messages=args.max_messages)
    settings_json = json.dumps({"chunking": args.chunking, **cfg.to_dict()})

    with open(args.chat, encoding="utf-8", errors="replace") as f:
        messages = parse_chat(f.read())
    by_id = {m.id: m for m in messages}

    if args.chunking == "conversation":
        chunks = chunk_with_config(messages, cfg)
    else:
        chunks = chunk_fixed(messages)
    print(f"{len(messages)} messages -> {len(chunks)} chunks ({args.chunking}) | config={settings_json}")

    anon = Anonymizer(messages)
    session_id = str(uuid.uuid4())
    rag.add_chat(session_id, chunks, anon, use_cache=not args.no_cache)

    with open(args.questions, newline="", encoding="utf-8") as f:
        questions = list(csv.DictReader(f))

    out_path = f"results_{args.chunking}.csv"
    columns = [
        "id", "group", "question", "expected_answer",
        "chatsift_answer", "found", "sources", "score", "notes", "config",
    ]
    rows = []
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        for q in questions:
            try:
                r = rag.answer(
                    session_id, q["question"], by_id, anon,
                    k=cfg.k, max_sources=cfg.max_sources, config=cfg,
                )
                answer, found = r["answer"], r["found"]
                sources = " | ".join(f"{s['sender']}: {s['text']}" for s in r["sources"])
            except Exception as e:
                answer, found, sources = f"ERROR: {e}", "", ""
            row = {
                "id": q["id"],
                "group": q["group"],
                "question": q["question"],
                "expected_answer": q["expected_answer"],
                "chatsift_answer": answer,
                "found": found,
                "sources": sources,
                "score": "",
                "notes": "",
                "config": settings_json,
            }
            writer.writerow(row)
            rows.append(row)
            print(f"  [{q['id']}] done")
            time.sleep(1)

    rag.delete_session(session_id)

    df = pd.DataFrame(rows)
    if not df.empty:
        summary = df.groupby("group", as_index=False).agg(
            questions=("id", "count"),
            found_true=("found", lambda s: sum(str(x).lower() == "true" for x in s)),
            found_false=("found", lambda s: sum(str(x).lower() == "false" for x in s)),
        )
        print("\nRun summary (before manual scoring):")
        print(summary.to_string(index=False))
    print(f"\nSaved {out_path}. Fill the 'score' column (0, 1 or 2) by hand, then run score.py")


if __name__ == "__main__":
    main()
