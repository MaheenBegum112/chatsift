"""Chatsift step 6: add up your 0/1/2 marks.

Usage:  python score.py results_conversation.csv
"""
import csv
import sys
from collections import defaultdict

GROUP_NAMES = {
    "1": "Easy facts",
    "2": "Harder / joined or corrected",
    "3": "Not in the chat (must refuse)",
    "4": "Messy real phrasing",
}


def main(path):
    points = defaultdict(int)
    maximum = defaultdict(int)
    unscored = 0

    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            s = (row.get("score") or "").strip()
            if s == "":
                unscored += 1
                continue
            if s not in {"0", "1", "2"}:
                sys.exit(f"Question {row['id']}: score must be 0, 1 or 2 (got '{s}').")
            points[row["group"]] += int(s)
            maximum[row["group"]] += 2

    if not maximum:
        sys.exit("No scores found. Fill the 'score' column first.")

    print(f"File: {path}\n")
    for g in sorted(maximum):
        pct = points[g] / maximum[g] * 100
        print(f"Group {g} ({GROUP_NAMES.get(g, '')}): {points[g]}/{maximum[g]}  ({pct:.0f}%)")

    total, total_max = sum(points.values()), sum(maximum.values())
    print(f"\nTOTAL: {total}/{total_max}  ({total / total_max * 100:.1f}%)")
    if "3" in maximum:
        print(f"Refusal score (Group 3): {points['3'] / maximum['3'] * 100:.0f}%")
    if unscored:
        print(f"\nNote: {unscored} question(s) have no score yet and were skipped.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python score.py results_conversation.csv")
    main(sys.argv[1])