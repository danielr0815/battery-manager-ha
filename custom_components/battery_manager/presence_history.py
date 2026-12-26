"""Elapsed-time interval arithmetic for absence learning."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, TypeIs

Span = tuple[float, float]


def stored_spans(rows: Any) -> list[Span]:
    """Read finite positive intervals from JSON storage."""
    if not isinstance(rows, list):
        return []
    return [
        (start, end)
        for row in rows
        if isinstance(row, list)
        and len(row) == 2
        and all(_timestamp(value) for value in row)
        and (start := row[0]) < (end := row[1])
    ]


def _timestamp(value: Any) -> TypeIs[float]:
    return type(value) in (float, int) and math.isfinite(value)


def automatic_spans(presence: dict[str, Any], kind: str, until: float) -> list[Span]:
    """Extract confirmed intervals of the requested kind."""
    rows = presence.get("intervals")
    if not isinstance(rows, list):
        return []
    result = []
    for row in rows:
        if not isinstance(row, dict) or row.get("kind") != kind:
            continue
        start, end = row.get("start"), row.get("end")
        if not _timestamp(start) or (end is not None and not _timestamp(end)):
            continue
        stop = until if end is None else min(end, until)
        if start < stop:
            result.append((start, stop))
    return merge_spans(result)


def merge_spans(spans: list[Span]) -> list[Span]:
    """Represent a union as sorted, disjoint half-open intervals."""
    result: list[Span] = []
    for start, end in sorted(spans):
        if result and start <= result[-1][1]:
            result[-1] = (result[-1][0], max(end, result[-1][1]))
        else:
            result.append((start, end))
    return result


def clipped_spans(spans: list[Span], start: float, end: float) -> list[Span]:
    return [
        (max(start, left), min(end, right))
        for left, right in spans
        if max(start, left) < min(end, right)
    ]


def subtract_spans(spans: list[Span], excluded: list[Span]) -> list[Span]:
    """Subtract disjoint half-open spans from an already merged union."""
    remaining = []
    for start, end in spans:
        cursor = start
        for left, right in clipped_spans(excluded, start, end):
            if cursor < left:
                remaining.append((cursor, left))
            cursor = right
        if cursor < end:
            remaining.append((cursor, end))
    return remaining


def on_spans(
    changes: list[tuple[datetime, bool | None]], start: datetime, end: datetime
) -> list[Span]:
    """Turn ordered Recorder transitions into confirmed ON intervals."""
    stop = end.timestamp()
    cursor = start.timestamp()
    active = False
    result = []
    for at, value in changes:
        edge = at.timestamp()
        if edge >= stop:
            break
        if active and cursor < edge:
            result.append((cursor, edge))
        cursor = max(cursor, edge)
        active = value is True
    if active and cursor < stop:
        result.append((cursor, stop))
    return merge_spans(result)
