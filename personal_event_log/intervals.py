"""Half-open integer interval helpers (§5.2)."""

from __future__ import annotations

from collections.abc import Iterable

Interval = tuple[int, int]


def merge_intervals(intervals: Iterable[Interval]) -> tuple[Interval, ...]:
    """Return maximal continuous segments of the union, ascending."""

    ordered = sorted((start, end) for start, end in intervals if end > start)
    merged: list[list[int]] = []
    for start, end in ordered:
        if merged and start <= merged[-1][1]:
            if end > merged[-1][1]:
                merged[-1][1] = end
        else:
            merged.append([start, end])
    return tuple((start, end) for start, end in merged)


def total_length(intervals: Iterable[Interval]) -> int:
    """Return the number of seconds covered by the union of *intervals*."""

    return sum(end - start for start, end in merge_intervals(intervals))


def intersect_with_day(
    start_s: int, end_s: int, day: Iterable[Interval]
) -> tuple[Interval, ...]:
    """Return the maximal continuous intersections of one fact with the day."""

    pieces = []
    for day_start, day_end in day:
        start = max(start_s, day_start)
        end = min(end_s, day_end)
        if end > start:
            pieces.append((start, end))
    return merge_intervals(pieces)


def contains(moment: int, day: Iterable[Interval]) -> bool:
    """Return ``True`` when *moment* belongs to the day interval set."""

    return any(start <= moment < end for start, end in day)


__all__ = ["Interval", "merge_intervals", "total_length", "intersect_with_day", "contains"]
