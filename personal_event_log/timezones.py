"""Detection of usable IANA time zone keys (§3.1).

Only relative names from the installed tzdb are accepted. The special files
``localtime``/``posixrules`` and the ``right/`` and ``posix/`` trees are
excluded. Failure detail never leaves this module as text.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone as _utc
from zoneinfo import ZoneInfo

from .intervals import Interval, merge_intervals

_EXCLUDED_KEYS = frozenset({"localtime", "posixrules"})
_EXCLUDED_PREFIXES = ("right/", "posix/")
_FORBIDDEN_COMPONENTS = frozenset({"", ".", ".."})


def is_supported_zone(key: object) -> bool:
    """Return ``True`` when *key* names an available, allowed IANA zone."""

    if not isinstance(key, str) or not key:
        return False
    if key in _EXCLUDED_KEYS:
        return False
    if key.startswith("/") or key.startswith("\\"):
        return False
    if key.startswith(_EXCLUDED_PREFIXES):
        return False
    if any(part in _FORBIDDEN_COMPONENTS for part in key.split("/")):
        return False
    try:
        ZoneInfo(key)
    except Exception:
        return False
    return True


def utc_day_intervals(day: date, key: str) -> tuple[Interval, ...]:
    """Return the exact UTC second intervals whose local date equals *day*.

    The set may be empty (skipped calendar date), contain one interval
    (ordinary day) or more than one when an offset change crosses midnight.
    """

    zone = ZoneInfo(key)
    window_start = _utc_midnight(day - timedelta(days=2))
    window_end = _utc_midnight(day + timedelta(days=3))
    day_start = _utc_midnight(day)
    day_end = day_start + 86_400
    pieces: list[Interval] = []
    for segment_start, segment_end, offset in _offset_segments(
        zone, window_start, window_end
    ):
        start = max(segment_start, day_start - offset)
        end = min(segment_end, day_end - offset)
        if end > start:
            pieces.append((start, end))
    return merge_intervals(pieces)


def _utc_midnight(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=_utc.utc).timestamp())


def _offset_seconds(zone: ZoneInfo, moment: int) -> int:
    offset = datetime.fromtimestamp(moment, zone).utcoffset()
    return int(offset.total_seconds()) if offset is not None else 0


def _offset_segments(
    zone: ZoneInfo, start: int, end: int
) -> list[tuple[int, int, int]]:
    """Split ``[start, end)`` into constant-UTC-offset segments."""

    segments: list[tuple[int, int, int]] = []
    cursor = start
    segment_start = start
    offset = _offset_seconds(zone, cursor)
    while cursor < end:
        probe = min(cursor + 3_600, end)
        if _offset_seconds(zone, probe) != offset:
            low, high = cursor + 1, probe
            while low < high:
                middle = (low + high) // 2
                if _offset_seconds(zone, middle) != offset:
                    high = middle
                else:
                    low = middle + 1
            segments.append((segment_start, low, offset))
            segment_start = low
            cursor = low
            offset = _offset_seconds(zone, cursor)
        else:
            cursor = probe
    segments.append((segment_start, end, offset))
    return segments


__all__ = ["is_supported_zone", "utc_day_intervals"]
