"""Agent spend circuit breaker.

Stops a session before it overspends: a cap on tokens, on model calls, on reported cost,
and a loop detector that trips when the same prompt is sent to the same model again and
again (the classic runaway agent). Limits are per HIF session and enforced in the request
path, before each provider call, so a tripped session never reaches the provider again.

Counters live in SQLite. With a database path they survive restarts and are shared by
every process that uses the same file (CLI, MCP server, gateway workers); each check runs
in an IMMEDIATE transaction so two processes cannot both take the last allowed call.
Without a path, an in-memory database keeps the same behaviour for one process.
"""

from __future__ import annotations

import hashlib
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


class SpendLimitExceeded(RuntimeError):
    """Raised when a session trips the circuit breaker. Never retried."""

    def __init__(self, session_id: str, reason: str):
        super().__init__(f"HIF session {session_id} stopped by the spend guard: {reason}")
        self.session_id = session_id
        self.reason = reason


@dataclass(frozen=True)
class SpendLimits:
    max_tokens: int = 500_000          # input + output tokens for the whole session
    max_calls: int = 100               # provider calls, retries and fallbacks included
    max_cost_usd: float | None = None  # only enforced when providers report a cost
    loop_repeat_limit: int = 3         # identical (model, prompt) calls allowed


_SCHEMA = """
CREATE TABLE IF NOT EXISTS spend_sessions (
    session_id TEXT PRIMARY KEY,
    tokens INTEGER NOT NULL DEFAULT 0,
    calls INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0,
    tripped TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS spend_fingerprints (
    session_id TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (session_id, fingerprint)
);
"""


def _fingerprint(model: str, system_prompt: str, user_prompt: str) -> str:
    digest = hashlib.sha256()
    for part in (model, system_prompt, user_prompt):
        digest.update(part.encode("utf-8", errors="replace"))
        digest.update(b"\x00")
    return digest.hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class SpendGuard:
    def __init__(self, limits: SpendLimits | None = None,
                 database_path: Path | str | None = None):
        self.limits = limits or SpendLimits()
        target = ":memory:"
        if database_path is not None:
            path = Path(database_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            target = str(path)
        # One connection per guard, serialised by a lock inside the process; SQLite's
        # IMMEDIATE transactions serialise writers across processes.
        self._db = sqlite3.connect(target, timeout=20, isolation_level=None,
                                   check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        if target != ":memory:":
            self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(_SCHEMA)
        self._lock = threading.Lock()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _row(self, session_id: str) -> sqlite3.Row:
        self._db.execute(
            "INSERT OR IGNORE INTO spend_sessions(session_id, updated_at) VALUES (?, ?)",
            (session_id, _now()),
        )
        return self._db.execute(
            "SELECT tokens, calls, cost_usd, tripped FROM spend_sessions WHERE session_id=?",
            (session_id,),
        ).fetchone()

    def _check(self, session_id: str, row: sqlite3.Row, fingerprint: str,
               model: str) -> str | None:
        """Return the reason to stop, or None and count the call."""
        limits = self.limits
        if row["tripped"]:
            return row["tripped"]
        if row["calls"] >= limits.max_calls:
            return f"{row['calls']} model calls reached the limit of {limits.max_calls}"
        if row["tokens"] >= limits.max_tokens:
            return f"{row['tokens']} tokens reached the limit of {limits.max_tokens}"
        if limits.max_cost_usd is not None and row["cost_usd"] >= limits.max_cost_usd:
            return (f"cost ${row['cost_usd']:.4f} reached the limit of "
                    f"${limits.max_cost_usd:.4f}")
        self._db.execute(
            "INSERT INTO spend_fingerprints(session_id, fingerprint, count) VALUES (?, ?, 1) "
            "ON CONFLICT(session_id, fingerprint) DO UPDATE SET count = count + 1",
            (session_id, fingerprint),
        )
        repeats = self._db.execute(
            "SELECT count FROM spend_fingerprints WHERE session_id=? AND fingerprint=?",
            (session_id, fingerprint),
        ).fetchone()["count"]
        if repeats > limits.loop_repeat_limit:
            return f"loop detected: the same prompt was sent to {model} {repeats} times"
        self._db.execute(
            "UPDATE spend_sessions SET calls = calls + 1, updated_at=? WHERE session_id=?",
            (_now(), session_id),
        )
        return None

    def before_call(self, session_id: str, model: str, system_prompt: str,
                    user_prompt: str) -> None:
        """Check the session before a provider call; raise if it must stop."""
        fingerprint = _fingerprint(model, system_prompt, user_prompt)
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._row(session_id)
                reason = self._check(session_id, row, fingerprint, model)
                if reason and not row["tripped"]:
                    self._db.execute(
                        "UPDATE spend_sessions SET tripped=?, updated_at=? WHERE session_id=?",
                        (reason, _now(), session_id),
                    )
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
        if reason:
            raise SpendLimitExceeded(session_id, reason)

    def record(self, session_id: str, input_tokens: int, output_tokens: int,
               cost_usd: float | None = None) -> None:
        tokens = max(0, input_tokens) + max(0, output_tokens)
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                self._row(session_id)
                self._db.execute(
                    "UPDATE spend_sessions SET tokens = tokens + ?, cost_usd = cost_usd + ?, "
                    "updated_at=? WHERE session_id=?",
                    (tokens, float(cost_usd or 0), _now(), session_id),
                )
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise

    def reset(self, session_id: str) -> None:
        """Clear a session's counters, for an operator who raises or lifts a stop."""
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            self._db.execute("DELETE FROM spend_fingerprints WHERE session_id=?", (session_id,))
            self._db.execute("DELETE FROM spend_sessions WHERE session_id=?", (session_id,))
            self._db.execute("COMMIT")

    def snapshot(self, session_id: str) -> dict[str, object]:
        with self._lock:
            row = self._db.execute(
                "SELECT tokens, calls, cost_usd, tripped FROM spend_sessions WHERE session_id=?",
                (session_id,),
            ).fetchone()
        tokens, calls, cost, tripped = (row["tokens"], row["calls"], row["cost_usd"],
                                        row["tripped"]) if row else (0, 0, 0.0, None)
        return {
            "tokens": tokens,
            "calls": calls,
            "cost_usd": round(cost, 6),
            "tripped": tripped,
            "limits": {
                "max_tokens": self.limits.max_tokens,
                "max_calls": self.limits.max_calls,
                "max_cost_usd": self.limits.max_cost_usd,
                "loop_repeat_limit": self.limits.loop_repeat_limit,
            },
        }
