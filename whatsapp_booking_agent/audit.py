"""Append-only audit event log.

Every meaningful thing the agent does (booking created, duplicate
webhook ignored, handoff requested, ...) is recorded as a plain dict.
The log is JSONL-ready: ``to_jsonl()`` can be written straight to a
file, a database table, or shipped to a log service in production.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone


class AuditLog:
    def __init__(self) -> None:
        self._events: list[dict] = []

    def record(self, event_type: str, at: datetime | None = None, **details) -> dict:
        event = {
            "event": event_type,
            "at": (at or datetime.now(timezone.utc)).isoformat(),
            **details,
        }
        self._events.append(event)
        return event

    @property
    def events(self) -> list[dict]:
        # Return a copy: callers can read history, never rewrite it.
        return list(self._events)

    def event_types(self) -> list[str]:
        return [e["event"] for e in self._events]

    def to_jsonl(self) -> str:
        return "\n".join(json.dumps(e, default=str) for e in self._events)
