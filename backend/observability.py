"""Phase 2 hardening & safe observability: per-IP rate limiting, structured logging, and JSONL metrics.

Privacy guarantee: NEVER log or record chat text, questions, answers, or user names.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


class RateLimiter:
    """Simple in-memory sliding-window per-IP rate limiter (requests per 60 seconds)."""

    def __init__(self, limit_per_minute: int = 30) -> None:
        self.limit_per_minute = max(1, limit_per_minute)
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, client_ip: str, now: Optional[float] = None) -> bool:
        """Return True if client_ip is within its per-minute quota, else False."""
        current = time.monotonic() if now is None else now
        with self._lock:
            q = self._hits[client_ip]
            while q and current - q[0] >= 60.0:
                q.popleft()
            if len(q) >= self.limit_per_minute:
                return False
            q.append(current)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


_metrics_lock = threading.Lock()


def get_logger() -> logging.Logger:
    """Return a structured logger for Chatsift request metadata."""
    logger = logging.getLogger("chatsift")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger


def record_metric(
    endpoint: str,
    method: str,
    status_code: int,
    latency_ms: float,
    chunks_retrieved: Optional[int] = None,
    tokens: Optional[dict[str, Optional[int]]] = None,
    metrics_path: Optional[str] = None,
) -> None:
    """Append one safe request metric record to the local JSON-lines file."""
    target = metrics_path or os.getenv("METRICS_FILE", "metrics.jsonl")
    entry: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "endpoint": endpoint,
        "method": method,
        "status_code": status_code,
        "latency_ms": round(latency_ms, 2),
    }
    if chunks_retrieved is not None:
        entry["chunks_retrieved"] = chunks_retrieved
    if tokens is not None:
        entry["tokens"] = tokens

    line = json.dumps(entry)
    logger = get_logger()
    logger.info(line)

    try:
        path = Path(target)
        path.parent.mkdir(parents=True, exist_ok=True)
        with _metrics_lock:
            with path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
    except OSError:
        # Never crash a user request if local disk metric writing fails
        pass
