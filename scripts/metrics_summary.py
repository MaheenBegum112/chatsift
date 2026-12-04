"""Summarize safe request metrics recorded in a Chatsift JSON-lines file.

Usage:
    python scripts/metrics_summary.py
    python scripts/metrics_summary.py --file backend/metrics.jsonl
"""
from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path


def percentile(values: list[float], pct: float) -> float:
    """Compute nearest-rank percentile on a non-empty list of floats."""
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return ordered[idx]


def summarize(path: Path) -> int:
    if not path.exists():
        print(f"No metrics file found at {path}. Send some requests first.")
        return 0

    rows = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))

    if not rows:
        print(f"Metrics file {path} is empty.")
        return 0

    by_endpoint: dict[str, list[float]] = defaultdict(list)
    statuses: Counter[int] = Counter()
    all_latencies: list[float] = []

    for r in rows:
        ep = r.get("endpoint", "unknown")
        lat = float(r.get("latency_ms", 0.0))
        by_endpoint[ep].append(lat)
        all_latencies.append(lat)
        statuses[int(r.get("status_code", 0))] += 1

    print(f"Metrics file: {path}")
    print(f"Total requests: {len(rows)}")
    print(f"Overall latency: median={statistics.median(all_latencies):.2f} ms, p95={percentile(all_latencies, 95):.2f} ms")
    print("Status codes:", ", ".join(f"{code}={cnt}" for code, cnt in sorted(statuses.items())))
    print("\nPer endpoint:")
    for ep in sorted(by_endpoint):
        lats = by_endpoint[ep]
        print(f"  {ep:<22} count={len(lats):<4} median={statistics.median(lats):.2f} ms  p95={percentile(lats, 95):.2f} ms")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Summarize Chatsift JSONL metrics.")
    parser.add_argument("--file", default="backend/metrics.jsonl", help="Path to metrics.jsonl")
    args = parser.parse_args()
    raise SystemExit(summarize(Path(args.file)))


if __name__ == "__main__":
    main()
