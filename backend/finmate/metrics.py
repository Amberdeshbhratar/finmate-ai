"""Live service metrics, kept in memory.

Aggregate counts and timings only: no user ids, messages or amounts are recorded.
They reset when the server restarts (and on free hosting the server sleeps when idle).
"""
from __future__ import annotations

import math
import threading
import time
from collections import Counter, defaultdict, deque

SKIP = {"/api/health", "/api/metrics", "/api/metrics/quality"}


def percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[max(0, math.ceil(pct / 100 * len(ordered)) - 1)], 1)


class Metrics:
    def __init__(self, keep: int = 5000):
        self.started = time.time()
        self._lock = threading.Lock()
        self._requests: deque = deque(maxlen=keep)     # (time, route, status, ms)
        self._copilot: deque = deque(maxlen=1000)      # (time, kind, intent, first_ms, total_ms, failed)

    def request(self, route: str, status: int, ms: float) -> None:
        if route in SKIP:
            return
        with self._lock:
            self._requests.append((time.time(), route, status, ms))

    def copilot(self, kind: str, intent: str | None, first_ms: float | None, total_ms: float, failed: bool) -> None:
        with self._lock:
            self._copilot.append((time.time(), kind, intent or "unknown", first_ms, total_ms, failed))

    def snapshot(self, minutes: int = 30) -> dict:
        with self._lock:
            reqs, bot = list(self._requests), list(self._copilot)
        now = time.time()
        times = [r[3] for r in reqs]
        errors = sum(1 for r in reqs if r[2] >= 500)
        by_route: dict[str, list] = defaultdict(list)
        for _, route, status, ms in reqs:
            by_route[route].append((status, ms))
        routes = [{"route": route, "count": len(rows), "p50_ms": percentile([m for _, m in rows], 50),
                   "p95_ms": percentile([m for _, m in rows], 95), "errors": sum(1 for s, _ in rows if s >= 500)}
                  for route, rows in by_route.items()]
        routes.sort(key=lambda r: r["count"], reverse=True)

        kinds = {}
        for kind in ("card", "model"):
            rows = [b for b in bot if b[1] == kind]
            kinds[kind] = {"count": len(rows),
                           "first_response_p50_ms": percentile([b[3] for b in rows if b[3] is not None], 50),
                           "first_response_p95_ms": percentile([b[3] for b in rows if b[3] is not None], 95),
                           "total_p50_ms": percentile([b[4] for b in rows], 50),
                           "total_p95_ms": percentile([b[4] for b in rows], 95),
                           "failed": sum(1 for b in rows if b[5])}
        timeline = []
        for back in range(minutes - 1, -1, -1):
            start = int(now // 60 - back) * 60
            rows = [r for r in reqs if start <= r[0] < start + 60]
            timeline.append({"minute": time.strftime("%H:%M", time.localtime(start)), "requests": len(rows),
                             "errors": sum(1 for r in rows if r[2] >= 500),
                             "p95_ms": percentile([r[3] for r in rows], 95) or 0})
        return {
            "uptime_seconds": int(now - self.started),
            "requests": {"total": len(reqs), "errors_5xx": errors,
                         "error_rate_pct": round(errors / len(reqs) * 100, 2) if reqs else 0.0,
                         "p50_ms": percentile(times, 50), "p95_ms": percentile(times, 95), "p99_ms": percentile(times, 99)},
            "routes": routes[:12],
            "copilot": {"total": len(bot), "by_kind": kinds,
                        "intents": dict(Counter(b[2] for b in bot).most_common(8))},
            "timeline": timeline,
        }
