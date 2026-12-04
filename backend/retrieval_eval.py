"""Retrieval-only evaluation harness (no answer generation calls, zero generation quota).

Usage:
    python retrieval_eval.py ../sample_data/fake_class_chat.txt ../sample_data/questions_sample.csv
    python retrieval_eval.py chat.txt questions.csv --k 4 --gap-minutes 30 --max-messages 20
"""
from __future__ import annotations

import argparse
import csv
import uuid
from pathlib import Path

import pandas as pd

import rag
from anonymize import Anonymizer
from chat_parser import parse_chat
from chunker import chunk_messages
from retrieval_config import RetrievalConfig


def parse_expected_ids(raw: str | None) -> set[int]:
    """Parse semicolon-separated message IDs (e.g. '44;47') into a set of ints."""
    if not raw:
        return set()
    return {int(part.strip()) for part in raw.split(";") if part.strip()}


def score_retrieval_row(hits: list[dict], expected_ids: set[int]) -> tuple[int, float]:
    """Return (hit_at_k, reciprocal_rank) for one question."""
    if not expected_ids:
        return 0, 0.0
    for rank, hit in enumerate(hits, start=1):
        if expected_ids.intersection(hit.get("message_ids", [])):
            return 1, 1.0 / rank
    return 0, 0.0


def evaluate_retrieval(
    chat_path: str | Path,
    questions_path: str | Path,
    config: RetrievalConfig,
    use_cache: bool = True,
) -> pd.DataFrame:
    """Run retrieval-only evaluation and return a per-question pandas DataFrame."""
    raw = Path(chat_path).read_text(encoding="utf-8", errors="replace")
    messages = parse_chat(raw)
    chunks = chunk_messages(messages, gap_minutes=config.gap_minutes, max_messages=config.max_messages)
    anon = Anonymizer(messages)

    session_id = f"eval-{uuid.uuid4()}"
    rag.add_chat(session_id, chunks, anon, use_cache=use_cache)

    rows = []
    try:
        with Path(questions_path).open(newline="", encoding="utf-8") as f:
            for q in csv.DictReader(f):
                expected_ids = parse_expected_ids(q.get("expected_message_ids"))
                if not expected_ids:
                    continue
                safe_q = anon.anonymize(q["question"])
                hits = rag.retrieve(session_id, safe_q, k=config.k)
                hit, rr = score_retrieval_row(hits, expected_ids)
                rows.append({
                    "id": q["id"],
                    "group": str(q["group"]),
                    "hit": hit,
                    "rr": rr,
                })
    finally:
        rag.delete_session(session_id)

    return pd.DataFrame(rows)


def print_summary(df: pd.DataFrame, k: int, scored_csv: str | None = None) -> None:
    if df.empty:
        print("No questions with expected_message_ids found.")
    else:
        grouped = df.groupby("group", as_index=False).agg(
            questions=("id", "count"),
            **{f"hit@{k}": ("hit", "mean"), "MRR": ("rr", "mean")},
        )
        print("Retrieval-only metrics per group:")
        print(grouped.to_string(index=False, float_format=lambda x: f"{x:.3f}"))
        print(
            f"\nOVERALL ({len(df)} questions): "
            f"hit@{k}={df['hit'].mean():.3f}  MRR={df['rr'].mean():.3f}"
        )

    if scored_csv and Path(scored_csv).exists():
        sdf = pd.read_csv(scored_csv)
        g3 = sdf[sdf["group"].astype(str) == "3"]
        if not g3.empty:
            refused = (g3["found"].astype(str).str.lower() == "false").mean() * 100
            print(f"\nGroup 3 refusal rate (found=false from {scored_csv}): {refused:.1f}% ({len(g3)} questions)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Retrieval-only evaluation (hit@k and MRR).")
    parser.add_argument("chat")
    parser.add_argument("questions")
    parser.add_argument("--k", type=int, default=None)
    parser.add_argument("--gap-minutes", type=int, default=None)
    parser.add_argument("--max-messages", type=int, default=None)
    parser.add_argument("--config", default=None, help="Path to JSON RetrievalConfig file")
    parser.add_argument("--no-cache", action="store_true", help="Disable disk embedding cache")
    parser.add_argument("--scored-csv", default=None, help="Optional results CSV to report Group 3 found=false rate")
    args = parser.parse_args()

    base = RetrievalConfig.from_json(args.config) if args.config else RetrievalConfig.from_env()
    cfg = base.with_overrides(k=args.k, gap_minutes=args.gap_minutes, max_messages=args.max_messages)
    print(f"Config: {cfg.to_dict()} | use_cache={not args.no_cache}\n")

    df = evaluate_retrieval(args.chat, args.questions, cfg, use_cache=not args.no_cache)
    print_summary(df, cfg.k, scored_csv=args.scored_csv)


if __name__ == "__main__":
    main()
