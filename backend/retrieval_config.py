"""Centralized chunking and retrieval configuration for Chatsift experiments."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional


@dataclass
class RetrievalConfig:
    """Holds chunking and retrieval settings so experiments change one variable at a time."""

    gap_minutes: int = 30
    max_messages: int = 20
    k: int = 4
    max_sources: int = 20
    use_noise_filter: bool = True
    order_chronologically: bool = False
    neighbor_chunks: int = 0
    retrieval_mode: str = "vector"  # vector | bm25 | hybrid

    @classmethod
    def from_env(cls) -> "RetrievalConfig":
        return cls(
            gap_minutes=int(os.getenv("GAP_MINUTES", "30")),
            max_messages=int(os.getenv("MAX_MESSAGES", "20")),
            k=int(os.getenv("RETRIEVAL_K", "4")),
            max_sources=int(os.getenv("MAX_SOURCES", "20")),
            use_noise_filter=os.getenv("USE_NOISE_FILTER", "true").lower() == "true",
            order_chronologically=os.getenv("ORDER_CHRONOLOGICALLY", "false").lower() == "true",
            neighbor_chunks=int(os.getenv("NEIGHBOR_CHUNKS", "0")),
            retrieval_mode=os.getenv("RETRIEVAL_MODE", "vector"),
        )

    @classmethod
    def from_json(cls, path: str | Path) -> "RetrievalConfig":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        base = cls.from_env()
        for key, val in data.items():
            if hasattr(base, key):
                setattr(base, key, val)
        return base

    def with_overrides(
        self,
        k: Optional[int] = None,
        gap_minutes: Optional[int] = None,
        max_messages: Optional[int] = None,
    ) -> "RetrievalConfig":
        data = asdict(self)
        if k is not None:
            data["k"] = k
        if gap_minutes is not None:
            data["gap_minutes"] = gap_minutes
        if max_messages is not None:
            data["max_messages"] = max_messages
        return RetrievalConfig(**data)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
