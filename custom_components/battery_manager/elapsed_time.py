"""Physical elapsed time across HA local clock changes."""

from datetime import UTC, datetime, timedelta


def instant(value: datetime) -> datetime:
    """Keep zone-free simulation clocks, normalize real HA clocks before arithmetic."""
    return value.astimezone(UTC) if value.tzinfo is not None else value


def elapsed(now: datetime, since: datetime) -> timedelta:
    """Equal ZoneInfo instances otherwise subtract wall time, ignoring fold."""
    return instant(now) - instant(since)
