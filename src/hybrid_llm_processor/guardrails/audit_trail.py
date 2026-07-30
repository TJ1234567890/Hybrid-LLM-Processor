"""SQLite-backed audit trail for every routing decision.

This is the privacy-compliance record *and* the data-gathering pipeline the
project spec asks for (accumulating routing/confidence/latency history to
retrain or retune thresholds later). Two deliberate choices:

1. Async (aiosqlite, not stdlib sqlite3) so a write never blocks the event
   loop -- under a load test, a blocking DB call on every request would
   corrupt the very latency numbers we're trying to measure honestly.
2. We store `redacted_text` (Presidio-anonymized), never the raw segment
   text. An audit log that itself becomes a second copy of the PII it's
   auditing would defeat the point of it.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import aiosqlite
from pydantic import BaseModel

_SCHEMA = """
CREATE TABLE IF NOT EXISTS routing_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT NOT NULL,
    segment_index INTEGER NOT NULL,
    timestamp_utc TEXT NOT NULL,
    entity_types TEXT NOT NULL,
    max_pii_score REAL NOT NULL,
    destination TEXT NOT NULL,
    reason TEXT NOT NULL,
    backend TEXT,
    model TEXT,
    latency_ms REAL,
    estimated_cost_usd REAL,
    redacted_text TEXT NOT NULL,
    circuit_state TEXT,
    error TEXT,
    mean_logprob REAL
);
CREATE INDEX IF NOT EXISTS idx_routing_decisions_request ON routing_decisions(request_id);
CREATE INDEX IF NOT EXISTS idx_routing_decisions_destination ON routing_decisions(destination);
"""


class AuditRecord(BaseModel):
    request_id: str
    segment_index: int
    entity_types: list[str]
    max_pii_score: float
    destination: str  # "local" | "cloud" | "blocked"
    reason: str
    redacted_text: str
    backend: str | None = None
    model: str | None = None
    latency_ms: float | None = None
    estimated_cost_usd: float | None = None
    circuit_state: str | None = None
    error: str | None = None
    # Mean token log-probability from the local model's own response, when
    # available (see QualityAssessor) -- stored so escalation trigger rate
    # and the confidence-vs-escalation relationship can be analyzed from the
    # audit trail after the fact, not just inferred from `reason` strings.
    mean_logprob: float | None = None


class AuditTrail:
    def __init__(self, db_path: str) -> None:
        self._db_path = db_path
        self._conn: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self._db_path)
        await self._conn.execute("PRAGMA journal_mode=WAL;")
        await self._conn.executescript(_SCHEMA)
        await self._conn.commit()

    async def record(self, record: AuditRecord) -> None:
        if self._conn is None:
            raise RuntimeError("AuditTrail.connect() must be called before record()")
        await self._conn.execute(
            """
            INSERT INTO routing_decisions
                (request_id, segment_index, timestamp_utc, entity_types, max_pii_score,
                 destination, reason, backend, model, latency_ms, estimated_cost_usd,
                 redacted_text, circuit_state, error, mean_logprob)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record.request_id,
                record.segment_index,
                datetime.now(timezone.utc).isoformat(),
                json.dumps(record.entity_types),
                record.max_pii_score,
                record.destination,
                record.reason,
                record.backend,
                record.model,
                record.latency_ms,
                record.estimated_cost_usd,
                record.redacted_text,
                record.circuit_state,
                record.error,
                record.mean_logprob,
            ),
        )
        await self._conn.commit()

    async def fetch_all(self) -> list[dict]:
        if self._conn is None:
            raise RuntimeError("AuditTrail.connect() must be called before fetch_all()")
        self._conn.row_factory = aiosqlite.Row
        async with self._conn.execute("SELECT * FROM routing_decisions") as cursor:
            rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None
