"""Helper CLI to find message IDs matching a keyword in a WhatsApp chat export.

Usage:
    python tools/find_messages.py sample_data/fake_class_chat.txt "DBMS"
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Allow importing backend modules when run from repo root
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from chat_parser import parse_chat  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Find message IDs matching a keyword.")
    parser.add_argument("chat", help="Path to WhatsApp .txt export")
    parser.add_argument("keyword", help="Case-insensitive keyword to search")
    args = parser.parse_args()

    raw = Path(args.chat).read_text(encoding="utf-8", errors="replace")
    messages = parse_chat(raw)
    needle = args.keyword.lower()

    matches = [m for m in messages if needle in m.text.lower()]
    print(f"Found {len(matches)} matching message(s) for {args.keyword!r}:\n")
    for m in matches:
        sender = m.sender or "SYSTEM"
        preview = m.text.replace("\n", " ")[:90]
        print(f"id={m.id:<4} | {m.timestamp:%Y-%m-%d %H:%M} | {sender:<15} | {preview}")


if __name__ == "__main__":
    main()
