"""Optional helper to plot a before/after per-group score comparison from two scored CSVs.

Usage:
    python scripts/plot_results.py --before backend/results_fixed.csv --after backend/results_conversation.csv --out comparison.png
"""
from __future__ import annotations

import argparse

import matplotlib.pyplot as plt
import pandas as pd


def load_group_pct(path: str) -> pd.Series:
    df = pd.read_csv(path)
    df = df[df["score"].notna() & (df["score"].astype(str).str.strip() != "")]
    df["score"] = df["score"].astype(float)
    grouped = df.groupby("group")["score"].agg(["sum", "count"])
    return (grouped["sum"] / (grouped["count"] * 2.0)) * 100.0


def main() -> None:
    parser = argparse.ArgumentParser(description="Plot before/after per-group accuracy bar chart.")
    parser.add_argument("--before", required=True, help="Path to baseline scored CSV")
    parser.add_argument("--after", required=True, help="Path to experiment scored CSV")
    parser.add_argument("--out", default="comparison.png", help="Output image path")
    args = parser.parse_args()

    comp = pd.DataFrame({"Before": load_group_pct(args.before), "After": load_group_pct(args.after)}).fillna(0.0)
    ax = comp.plot(kind="bar", rot=0, ylim=(0, 105), title="Chatsift Evaluation: Before vs After (%)")
    ax.set_xlabel("Question Group")
    ax.set_ylabel("Accuracy (%)")
    plt.tight_layout()
    plt.savefig(args.out, dpi=150)
    print(f"Saved chart to {args.out}")


if __name__ == "__main__":
    main()
