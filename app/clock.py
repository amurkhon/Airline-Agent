"""The current time. Code that depends on it calls `clock.now()`, so the evaluation can fix it."""

from datetime import UTC, datetime


def now() -> datetime:
    return datetime.now(UTC)
