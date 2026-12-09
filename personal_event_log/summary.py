"""Daily summary of one local calendar day (§5.2, §5.3).

Facts are read from one SQLite snapshot; all totals are derived from the same
evidence rows returned to the caller.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime

from .classification import classify
from .errors import ValidationError
from .intervals import contains, intersect_with_day, total_length
from .models import ActorTotal, DailySummary, Evidence, Event, Key, Span
from .timezones import is_supported_zone, utc_day_intervals

_MIN_YEAR = 2000
_MAX_YEAR = 2099
_ACTORS = ("user", "agent", "unknown")

Record = tuple[Event, int, object]


def validate_request(day: object, timezone_key: object) -> None:
    """Validate the explicit calendar date and report zone of a summary."""

    if isinstance(day, datetime) or not isinstance(day, date):
        raise ValidationError() from None
    if not _MIN_YEAR <= day.year <= _MAX_YEAR:
        raise ValidationError() from None
    if not is_supported_zone(timezone_key):
        raise ValidationError() from None


def summarize(
    day: date, timezone_key: str, records: Iterable[Record]
) -> DailySummary:
    """Build the summary from facts and their latest revision values."""

    day_intervals = utc_day_intervals(day, timezone_key)
    entries: list[tuple[tuple[int, str, str], Evidence]] = []
    for fact, revision, category in records:
        spans = _spans_for(fact, day_intervals)
        if spans is None:
            continue
        effective = category if category is not None else classify(fact.event_type).category
        evidence = Evidence(
            key=Key(source=fact.source, source_event_id=fact.source_event_id),
            actor=fact.actor,
            project=fact.project,
            run_id=fact.run_id,
            source_ref=fact.source_ref,
            category=effective,
            category_revision=revision,
            duration_s=fact.duration_s,
            duration_basis=fact.duration_basis,
            spans=spans,
        )
        sort_key = (fact.started_at_s, fact.source, fact.source_event_id)
        entries.append((sort_key, evidence))
    entries.sort(key=lambda entry: entry[0])
    evidence_rows = tuple(evidence for _, evidence in entries)
    totals = {
        actor: _actor_total([row for row in evidence_rows if row.actor == actor])
        for actor in _ACTORS
    }
    return DailySummary(
        day=day,
        timezone=timezone_key,
        user=totals["user"],
        agent=totals["agent"],
        unknown=totals["unknown"],
        evidence=evidence_rows,
    )


def _spans_for(fact: Event, day_intervals: tuple[tuple[int, int], ...]) -> tuple[Span, ...] | None:
    duration = fact.duration_s
    if duration is None or duration == 0:
        return () if contains(fact.started_at_s, day_intervals) else None
    end_s = fact.started_at_s + duration
    pieces = intersect_with_day(fact.started_at_s, end_s, day_intervals)
    if not pieces:
        return None
    return tuple(Span(start, end) for start, end in pieces)


def _actor_total(rows: list[Evidence]) -> ActorTotal:
    return ActorTotal(
        event_count=len(rows),
        unknown_duration_count=sum(1 for row in rows if row.duration_s is None),
        covered_s=total_length(
            (span.start_s, span.end_s) for row in rows for span in row.spans
        ),
    )


__all__ = ["validate_request", "summarize"]
