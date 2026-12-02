"""Chatsift step 5: run your test questions through the pipeline and save the answers for scoring.

Usage:
    python evaluate.py demo_chat.txt questions.csv --chunking conversation
    python evaluate.py demo_chat.txt questions.csv --chunking fixed

questions.csv needs these columns:  id,group,question,expected_answer
Output: results_<chunking>.csv  (fill in the 'score' column by hand: 0, 1 or 2)
"""
import argparse
import csv
import time
import uuid

import rag
from anonymize import Anonymizer
from chat_parser import parse_chat
from chunker import _make_chunk, chunk_messages


def chunk_fixed(messages, size=5):
    """Baseline: every `size` messages become one chunk. No noise filter, no time gaps."""
    real = [m for m in messages if not m.is_system]
    return [_make_chunk(i // size, real[i:i + size]) for i in range(0, len(real), size)]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("chat")
    parser.add_argument("questions")
    parser.add_argument("--chunking", choices=["conversation", "fixed"], default="conversation")
    args = parser.parse_args()

    with open(args.chat, encoding="utf-8", errors="replace") as f:
        messages = parse_chat(f.read())
    by_id = {m.id: m for m in messages}

    chunks = chunk_messages(messages) if args.chunking == "conversation" else chunk_fixed(messages)
    print(f"{len(messages)} messages -> {len(chunks)} chunks ({args.chunking})")

    anon = Anonymizer(messages)
    session_id = str(uuid.uuid4())
    rag.add_chat(session_id, chunks, anon)

    with open(args.questions, newline="", encoding="utf-8") as f:
        questions = list(csv.DictReader(f))

    out_path = f"results_{args.chunking}.csv"
    columns = ["id", "group", "question", "expected_answer", "chatsift_answer", "found", "sources", "score", "notes"]
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        for q in questions:
            try:
                r = rag.answer(session_id, q["question"], by_id, anon)
                answer, found = r["answer"], r["found"]
                sources = " | ".join(f"{s['sender']}: {s['text']}" for s in r["sources"])
            except Exception as e:  # keep going, so one failure does not lose the others
                answer, found, sources = f"ERROR: {e}", "", ""
            writer.writerow({
                "id": q["id"], "group": q["group"], "question": q["question"],
                "expected_answer": q["expected_answer"], "chatsift_answer": answer,
                "found": found, "sources": sources, "score": "", "notes": "",
            })
            print(f"  [{q['id']}] done")
            time.sleep(1)  # be gentle with the free-tier rate limit

    rag.delete_session(session_id)
    print(f"Saved {out_path}. Open it, fill the 'score' column (0, 1 or 2), then run score.py")


if __name__ == "__main__":
    main()