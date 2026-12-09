"""Acceptance calendar regressions: DST, skipped date and a split day."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

from personal_event_log import EventLog, Span

from fixplan_helpers import make_event


def utc_moment(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> int:
    return int(datetime(year, month, day, hour, minute, tzinfo=timezone.utc).timestamp())


def test_berlin_spring_forward_day(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    log.put(
        make_event(
            source_event_id="berlin",
            source_ref="src://manual/berlin",
            started_at_s=utc_moment(2026, 3, 28, 23),
            duration_s=82_800,
            duration_basis="measured",
            timezone="Europe/Berlin",
        )
    )
    summary = log.daily_summary(date(2026, 3, 29), "Europe/Berlin")
    assert summary.evidence[0].spans == (
        Span(utc_moment(2026, 3, 28, 23), utc_moment(2026, 3, 29, 22)),
    )
    assert summary.user.covered_s == 82_800
    log.close()


def test_apia_skipped_calendar_date(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    log.put(
        make_event(
            source_event_id="apia",
            source_ref="src://manual/apia",
            started_at_s=utc_moment(2011, 12, 29),
            duration_s=3 * 86_400,
            duration_basis="measured",
            timezone="Pacific/Apia",
        )
    )
    summary = log.daily_summary(date(2011, 12, 30), "Pacific/Apia")
    assert summary.evidence == ()
    assert summary.user.event_count == 0
    log.close()


def test_st_johns_split_day_keeps_gap_out(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    day_start = utc_moment(2009, 11, 1, 2, 30)
    log.put(
        make_event(
            source_event_id="covered",
            source_ref="src://manual/covered",
            started_at_s=day_start,
            duration_s=90_000,
            duration_basis="measured",
            timezone="America/St_Johns",
        )
    )
    log.put(
        make_event(
            source_event_id="gap",
            source_ref="src://manual/gap",
            started_at_s=utc_moment(2009, 11, 1, 3),
            timezone="America/St_Johns",
        )
    )

    summary = log.daily_summary(date(2009, 11, 1), "America/St_Johns")
    rows = {row.key.source_event_id: row for row in summary.evidence}
    assert set(rows) == {"covered"}
    assert rows["covered"].spans == (
        Span(utc_moment(2009, 11, 1, 2, 30), utc_moment(2009, 11, 1, 2, 31)),
        Span(utc_moment(2009, 11, 1, 3, 30), utc_moment(2009, 11, 2, 3, 30)),
    )
    assert summary.user.covered_s == 86_460

    previous = log.daily_summary(date(2009, 10, 31), "America/St_Johns")
    assert [row.key.source_event_id for row in previous.evidence] == ["covered", "gap"]
    assert previous.evidence[0].spans == (
        Span(utc_moment(2009, 11, 1, 2, 31), utc_moment(2009, 11, 1, 3, 30)),
    )
    assert previous.user.covered_s == 3_540
    log.close()
