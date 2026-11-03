"""Append-only log of actionable signals (immutable once written), for later live evaluation."""

import json
import threading
from pathlib import Path

from app.market_session import now_ist


class PredictionLog:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._keys: set[str] = set()
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    self._keys.add(json.loads(line)["key"])
                except (ValueError, KeyError):
                    continue

    def record(self, key: str, entry: dict) -> bool:
        """Append once per key; existing lines are never modified."""
        with self._lock:
            if key in self._keys:
                return False
            self._keys.add(key)
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"key": key, "logged_at": now_ist().isoformat(), **entry}, default=str) + "\n")
            return True

    def recent(self, limit: int = 100) -> list[dict]:
        if not self._path.exists():
            return []
        lines = self._path.read_text(encoding="utf-8").splitlines()[-limit:]
        return [json.loads(x) for x in reversed(lines)]


def signal_entry(symbol: str, timeframe: str, sig: dict) -> dict:
    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "strategy": sig.get("method"),
        "label": sig.get("signal"),
        "score": sig.get("score"),
        "candle_time": sig.get("last_candle_time"),
        "factors": {f["key"]: f["points"] for f in sig.get("factors", [])},
        "regime": (sig.get("regime") or {}).get("label"),
        "scenario": sig.get("scenario"),
    }
