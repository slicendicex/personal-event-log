"""Developer tests for PEL-05: daily summary and reproducible evidence."""

from __future__ import annotations

import dataclasses
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from personal_event_log import (
    ActorTotal,
    ClosedError,
    DailySummary,
    Event,
    EventLog,
    Evidence,
    Key,
    Span,
    ValidationError,
)


def moment(zone: str, year: int, month: int, day: int, hour: int, minute: int = 0) -> int:
    return int(
        datetime(year, month, day, hour, minute, tzinfo=ZoneInfo(zone)).timestamp()
    )


def utc_moment(year: int, month: int, day: int, hour: int, minute: int = 0) -> int:
    return int(datetime(year, month, day, hour, minute, tzinfo=ZoneInfo("UTC")).timestamp())


def event(
    source: str,
    source_id: str,
    source_ref: str,
    started_at_s: int,
    actor: str,
    event_type: str,
    *,
    duration_s: int | None = None,
    duration_basis: str | None = None,
    run_id: str | None = None,
    project: str | None = None,
    timezone: str = "Europe/Moscow",
) -> Event:
    return Event(
        source=source,
        source_event_id=source_id,
        started_at_s=started_at_s,
        timezone=timezone,
        actor=actor,
        event_type=event_type,
        project=project,
        summary="Событие дня",
        source_ref=source_ref,
        duration_s=duration_s,
        duration_basis=duration_basis,
        run_id=run_id,
    )


MOSCOW = "Europe/Moscow"


def control_events() -> dict[str, Event]:
    return {
        "A": event(
            "activitywatch",
            "a1",
            "src://activitywatch/a1",
            moment(MOSCOW, 2026, 12, 7, 23, 50),
            "user",
            "editor.active",
            duration_s=1800,
            duration_basis="measured",
            project="demo",
        ),
        "B": event(
            "vscode",
            "b1",
            "src://vscode/b1",
            moment(MOSCOW, 2026, 12, 8, 0, 10),
            "user",
            "editor.active",
            duration_s=1800,
            duration_basis="measured",
        ),
        "C": event(
            "hermes",
            "c1",
            "src://hermes/c1",
            moment(MOSCOW, 2026, 12, 8, 0, 5),
            "agent",
            "agent.run",
            duration_s=1800,
            duration_basis="measured",
            run_id="r1",
        ),
        "D": event(
            "hermes",
            "d1",
            "src://hermes/d1",
            moment(MOSCOW, 2026, 12, 8, 0, 25),
            "agent",
            "agent.run",
            duration_s=1200,
            duration_basis="measured",
            run_id="r2",
        ),
        "E": event(
            "github",
            "e1",
            "https://github.com/example/demo/pull/1",
            moment(MOSCOW, 2026, 12, 8, 0, 15),
            "user",
            "git.commit",
        ),
        "F": event(
            "manual",
            "f1",
            "src://manual/f1",
            moment(MOSCOW, 2026, 12, 8, 0, 40),
            "user",
            "manual.note",
            duration_s=0,
            duration_basis="declared",
        ),
        "G": event(
            "github",
            "g1",
            "https://github.com/example/demo/pull/2",
            moment(MOSCOW, 2026, 12, 8, 0, 30),
            "unknown",
            "github.review",
        ),
    }


def build_control_log(tmp_path: Path) -> tuple[EventLog, dict[str, Event]]:
    log = EventLog.open(tmp_path / "log.db")
    events = control_events()
    for key in reversed(list(events)):
        assert log.put(events[key]) == "inserted"
    log.set_category(Key(source="vscode", source_event_id="b1"), "review", expected_revision=0)
    return log, events


# --- record types -----------------------------------------------------------


def test_span_structure() -> None:
    assert [field.name for field in dataclasses.fields(Span)] == ["start_s", "end_s"]
    span = Span(start_s=10, end_s=20)
    assert (span.start_s, span.end_s) == (10, 20)


def test_span_equality_and_immutability() -> None:
    assert Span(10, 20) == Span(10, 20)
    assert Span(10, 20) != Span(10, 21)
    span = Span(10, 20)
    with pytest.raises(dataclasses.FrozenInstanceError):
        span.end_s = 30  # type: ignore[misc]
    assert span.end_s == 20


def test_evidence_structure() -> None:
    assert [field.name for field in dataclasses.fields(Evidence)] == [
        "key",
        "actor",
        "project",
        "run_id",
        "source_ref",
        "category",
        "category_revision",
        "duration_s",
        "duration_basis",
        "spans",
    ]


def test_evidence_equality_and_immutability() -> None:
    def sample(**overrides: object) -> Evidence:
        fields: dict[str, object] = {
            "key": Key(source="manual", source_event_id="m1"),
            "actor": "user",
            "project": None,
            "run_id": None,
            "source_ref": "src://manual/m1",
            "category": "other",
            "category_revision": 0,
            "duration_s": None,
            "duration_basis": None,
            "spans": (),
        }
        fields.update(overrides)
        return Evidence(**fields)  # type: ignore[arg-type]

    assert sample() == sample()
    assert sample() != sample(category="review")
    item = sample()
    with pytest.raises(dataclasses.FrozenInstanceError):
        item.category = "review"  # type: ignore[misc]
    assert item.category == "other"


def test_actor_total_structure() -> None:
    assert [field.name for field in dataclasses.fields(ActorTotal)] == [
        "event_count",
        "unknown_duration_count",
        "covered_s",
    ]
    total = ActorTotal(1, 2, 3)
    assert (total.event_count, total.unknown_duration_count, total.covered_s) == (1, 2, 3)
    assert total == ActorTotal(1, 2, 3)
    assert total != ActorTotal(1, 2, 4)
    with pytest.raises(dataclasses.FrozenInstanceError):
        total.covered_s = 9  # type: ignore[misc]
    assert total.covered_s == 3


def test_daily_summary_structure() -> None:
    assert [field.name for field in dataclasses.fields(DailySummary)] == [
        "day",
        "timezone",
        "user",
        "agent",
        "unknown",
        "evidence",
    ]
    empty = ActorTotal(0, 0, 0)
    summary = DailySummary(date(2026, 12, 8), MOSCOW, empty, empty, empty, ())
    assert summary.day == date(2026, 12, 8)
    assert summary.timezone == MOSCOW
    assert summary.evidence == ()
    assert summary == DailySummary(date(2026, 12, 8), MOSCOW, empty, empty, empty, ())
    assert summary != DailySummary(date(2026, 12, 9), MOSCOW, empty, empty, empty, ())
    with pytest.raises(dataclasses.FrozenInstanceError):
        summary.day = date(2026, 12, 9)  # type: ignore[misc]
    assert summary.day == date(2026, 12, 8)


# --- control day ------------------------------------------------------------


def triple(total: ActorTotal) -> tuple[int, int, int]:
    return (total.event_count, total.unknown_duration_count, total.covered_s)


def test_control_day_evidence_order(tmp_path: Path) -> None:
    log, _ = build_control_log(tmp_path)
    summary = log.daily_summary(date(2026, 12, 8), MOSCOW)
    assert [row.key.source_event_id for row in summary.evidence] == [
        "a1",
        "c1",
        "b1",
        "e1",
        "d1",
        "g1",
        "f1",
    ]
    log.close()


def test_control_day_totals(tmp_path: Path) -> None:
    log, _ = build_control_log(tmp_path)
    summary = log.daily_summary(date(2026, 12, 8), MOSCOW)
    assert triple(summary.user) == (4, 1, 2400)
    assert triple(summary.agent) == (2, 0, 2400)
    assert triple(summary.unknown) == (1, 1, 0)
    assert (summary.day, summary.timezone) == (date(2026, 12, 8), MOSCOW)
    log.close()


def test_control_day_categories_and_revisions(tmp_path: Path) -> None:
    log, _ = build_control_log(tmp_path)
    summary = log.daily_summary(date(2026, 12, 8), MOSCOW)
    rows = {row.key.source_event_id: row for row in summary.evidence}
    assert (rows["b1"].category, rows["b1"].category_revision) == ("review", 1)
    assert (rows["a1"].category, rows["a1"].category_revision) == ("development", 0)
    assert rows["a1"].duration_s == 1800
    log.close()


def test_control_day_spans_are_clipped(tmp_path: Path) -> None:
    log, _ = build_control_log(tmp_path)
    summary = log.daily_summary(date(2026, 12, 8), MOSCOW)
    rows = {row.key.source_event_id: row for row in summary.evidence}
    day_start = moment(MOSCOW, 2026, 12, 8, 0, 0)
    assert rows["a1"].spans == (Span(day_start, day_start + 1200),)
    assert rows["b1"].spans == (
        Span(day_start + 600, day_start + 2400),
    )
    assert rows["e1"].spans == ()
    assert rows["f1"].spans == ()
    assert rows["g1"].spans == ()
    log.close()


def test_previous_day_keeps_first_part(tmp_path: Path) -> None:
    log, _ = build_control_log(tmp_path)
    previous = log.daily_summary(date(2026, 12, 7), MOSCOW)
    assert triple(previous.user) == (1, 0, 600)
    assert previous.evidence[0].spans == (
        Span(moment(MOSCOW, 2026, 12, 7, 23, 50), moment(MOSCOW, 2026, 12, 8, 0, 0)),
    )
    log.close()


def test_report_zone_selects_calendar_day(tmp_path: Path) -> None:
    log, _ = build_control_log(tmp_path)
    summary = log.daily_summary(date(2026, 12, 8), "UTC")
    assert summary.evidence == ()
    assert triple(summary.user) == (0, 0, 0)
    assert triple(summary.agent) == (0, 0, 0)
    assert triple(summary.unknown) == (0, 0, 0)
    log.close()


def test_point_at_next_midnight_is_excluded(tmp_path: Path) -> None:
    log, _ = build_control_log(tmp_path)
    log.put(
        event(
            "manual",
            "n1",
            "src://manual/n1",
            moment(MOSCOW, 2026, 12, 9, 0, 0),
            "user",
            "manual.note",
            duration_s=600,
            duration_basis="declared",
        )
    )
    summary = log.daily_summary(date(2026, 12, 8), MOSCOW)
    assert "n1" not in [row.key.source_event_id for row in summary.evidence]
    log.close()


def test_evidence_preserves_fact_fields(tmp_path: Path) -> None:
    log, events = build_control_log(tmp_path)
    summary = log.daily_summary(date(2026, 12, 8), MOSCOW)
    for row in summary.evidence:
        fact = events[row.key.source_event_id[0].upper()]
        assert row.actor == fact.actor
        assert row.project == fact.project
        assert row.source_ref == fact.source_ref
        assert row.duration_s == fact.duration_s
        assert row.duration_basis == fact.duration_basis
        assert row.run_id == fact.run_id
    log.close()


def test_control_day_reproducible(tmp_path: Path) -> None:
    log, _ = build_control_log(tmp_path)
    first = log.daily_summary(date(2026, 12, 8), MOSCOW)
    second = log.daily_summary(date(2026, 12, 8), MOSCOW)
    assert first == second
    log.close()


def test_totals_are_recoverable_from_evidence(tmp_path: Path) -> None:
    log, _ = build_control_log(tmp_path)
    summary = log.daily_summary(date(2026, 12, 8), MOSCOW)
    for actor in ("user", "agent", "unknown"):
        rows = [row for row in summary.evidence if row.actor == actor]
        seconds = set()
        for row in rows:
            for span in row.spans:
                seconds.update(range(span.start_s, span.end_s))
        total = getattr(summary, actor)
        assert total.event_count == len(rows)
        assert total.unknown_duration_count == sum(
            1 for row in rows if row.duration_s is None
        )
        assert total.covered_s == len(seconds)
    log.close()


# --- day length edge cases --------------------------------------------------


def test_spring_forward_berlin(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    log.put(
        event(
            "manual",
            "s1",
            "src://manual/s1",
            utc_moment(2026, 3, 28, 23),
            "user",
            "manual.note",
            duration_s=82_800,
            duration_basis="measured",
        )
    )
    summary = log.daily_summary(date(2026, 3, 29), "Europe/Berlin")
    assert len(summary.evidence) == 1
    assert summary.evidence[0].spans == (
        Span(utc_moment(2026, 3, 28, 23), utc_moment(2026, 3, 29, 22)),
    )
    assert summary.user.covered_s == 82_800
    log.close()


def test_fall_back_berlin_keeps_both_hours(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    log.put(
        event(
            "manual",
            "f1",
            "src://manual/f1",
            utc_moment(2026, 10, 24, 22),
            "user",
            "manual.note",
            duration_s=90_000,
            duration_basis="measured",
        )
    )
    summary = log.daily_summary(date(2026, 10, 25), "Europe/Berlin")
    assert summary.evidence[0].spans == (
        Span(utc_moment(2026, 10, 24, 22), utc_moment(2026, 10, 25, 23)),
    )
    assert summary.user.covered_s == 90_000
    log.close()


def test_repeated_hour_single_fact(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    log.put(
        event(
            "manual",
            "r1",
            "src://manual/r1",
            utc_moment(2009, 11, 1, 5, 30),
            "user",
            "manual.note",
            duration_s=3_600,
            duration_basis="measured",
        )
    )
    summary = log.daily_summary(date(2009, 11, 1), "America/New_York")
    assert summary.evidence[0].spans == (
        Span(utc_moment(2009, 11, 1, 5, 30), utc_moment(2009, 11, 1, 6, 30)),
    )
    assert summary.user.covered_s == 3_600
    log.close()


def test_skipped_calendar_date_is_empty(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    log.put(
        event(
            "manual",
            "p1",
            "src://manual/p1",
            utc_moment(2011, 12, 29, 0),
            "user",
            "manual.note",
            duration_s=3 * 86_400,
            duration_basis="measured",
        )
    )
    summary = log.daily_summary(date(2011, 12, 30), "Pacific/Apia")
    assert summary.evidence == ()
    assert triple(summary.user) == (0, 0, 0)
    log.close()


def test_interval_ending_at_day_start_is_excluded(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    log.put(
        event(
            "manual",
            "e1",
            "src://manual/e1",
            utc_moment(2026, 12, 8, 0) - 600,
            "user",
            "manual.note",
            duration_s=600,
            duration_basis="measured",
            timezone="UTC",
        )
    )
    assert log.daily_summary(date(2026, 12, 8), "UTC").evidence == ()
    log.close()


# --- ordering ---------------------------------------------------------------


def test_ascii_source_order(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    start = utc_moment(2026, 12, 8, 12)
    log.put(event("vscode", "z1", "src://vscode/z1", start, "user", "editor.active", timezone="UTC"))
    log.put(
        event(
            "github",
            "a1",
            "https://github.com/example/demo/pull/9",
            start,
            "user",
            "github.review",
            timezone="UTC",
        )
    )
    summary = log.daily_summary(date(2026, 12, 8), "UTC")
    assert [row.key.source for row in summary.evidence] == ["github", "vscode"]
    log.close()


def test_ascii_id_order(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    start = utc_moment(2026, 12, 8, 12)
    for source_id in ("b", "a", "B"):
        log.put(
            event("manual", source_id, f"src://manual/{source_id}", start, "user", "manual.note", timezone="UTC")
        )
    summary = log.daily_summary(date(2026, 12, 8), "UTC")
    assert [row.key.source_event_id for row in summary.evidence] == ["B", "a", "b"]
    log.close()


# --- actors -----------------------------------------------------------------


def test_actors_are_separate(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    start = utc_moment(2026, 12, 8, 12)
    log.put(event("manual", "u1", "src://manual/u1", start, "user", "manual.note", duration_s=22, duration_basis="measured", timezone="UTC"))
    log.put(event("manual", "a1", "src://manual/a1", start, "agent", "agent.run", duration_s=22, duration_basis="measured", run_id="r1", timezone="UTC"))
    log.put(event("manual", "n1", "src://manual/n1", start, "unknown", "manual.note", duration_s=22, duration_basis="measured", timezone="UTC"))
    summary = log.daily_summary(date(2026, 12, 8), "UTC")
    assert triple(summary.user) == (1, 0, 22)
    assert triple(summary.agent) == (1, 0, 22)
    assert triple(summary.unknown) == (1, 0, 22)
    log.close()


def test_actor_independent_of_category(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    log.put(
        event(
            "github",
            "c1",
            "https://github.com/example/demo/pull/3",
            utc_moment(2026, 12, 8, 12),
            "agent",
            "git.commit",
            duration_s=60,
            duration_basis="measured",
            timezone="UTC",
        )
    )
    summary = log.daily_summary(date(2026, 12, 8), "UTC")
    row = summary.evidence[0]
    assert (row.actor, row.category) == ("agent", "development")
    assert triple(summary.agent) == (1, 0, 60)
    assert triple(summary.user) == (0, 0, 0)
    log.close()


# --- coverage ---------------------------------------------------------------


def test_declared_duration_counts(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    log.put(
        event(
            "manual",
            "d1",
            "src://manual/d1",
            utc_moment(2026, 12, 8, 10),
            "user",
            "manual.note",
            duration_s=600,
            duration_basis="declared",
            timezone="UTC",
        )
    )
    summary = log.daily_summary(date(2026, 12, 8), "UTC")
    assert summary.user.covered_s == 600
    assert summary.evidence[0].duration_basis == "declared"
    log.close()


def test_union_merges_touching_but_not_gap(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    start = utc_moment(2026, 12, 8, 0)
    for index, (offset, duration) in enumerate(((0, 20), (20, 10), (40, 20))):
        log.put(
            event(
                "manual",
                f"b{index}",
                f"src://manual/b{index}",
                start + offset,
                "user",
                "manual.note",
                duration_s=duration,
                duration_basis="measured",
                timezone="UTC",
            )
        )
    summary = log.daily_summary(date(2026, 12, 8), "UTC")
    assert summary.user.covered_s == 50
    log.close()


def test_nested_interval_keeps_coverage(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    start = utc_moment(2026, 12, 8, 10)
    log.put(event("manual", "outer", "src://manual/outer", start, "user", "manual.note", duration_s=100, duration_basis="measured", timezone="UTC"))
    summary = log.daily_summary(date(2026, 12, 8), "UTC")
    assert summary.user.covered_s == 100
    log.put(event("manual", "inner", "src://manual/inner", start + 10, "user", "manual.note", duration_s=20, duration_basis="measured", timezone="UTC"))
    after = log.daily_summary(date(2026, 12, 8), "UTC")
    assert after.user.covered_s == 100
    assert after.user.event_count == 2
    log.close()


def test_recategorization_keeps_coverage(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    log.put(event("manual", "c1", "src://manual/c1", utc_moment(2026, 12, 8, 10), "user", "manual.note", duration_s=600, duration_basis="measured", timezone="UTC"))
    before = log.daily_summary(date(2026, 12, 8), "UTC")
    log.set_category(Key(source="manual", source_event_id="c1"), "review", expected_revision=0)
    after = log.daily_summary(date(2026, 12, 8), "UTC")
    assert before.user.covered_s == after.user.covered_s == 600
    log.close()


def test_late_fact_appears_in_next_query(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    assert log.daily_summary(date(2026, 12, 8), "UTC").evidence == ()
    log.put(event("manual", "late", "src://manual/late", utc_moment(2026, 12, 8, 9), "user", "manual.note", timezone="UTC"))
    summary = log.daily_summary(date(2026, 12, 8), "UTC")
    assert [row.key.source_event_id for row in summary.evidence] == ["late"]
    log.close()


def test_removed_correction_keeps_revision_number(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    log.put(event("manual", "r1", "src://manual/r1", utc_moment(2026, 12, 8, 9), "user", "editor.active", timezone="UTC"))
    key = Key(source="manual", source_event_id="r1")
    log.set_category(key, "review", expected_revision=0)
    log.set_category(key, None, expected_revision=1)
    row = log.daily_summary(date(2026, 12, 8), "UTC").evidence[0]
    assert (row.category, row.category_revision) == ("development", 2)
    card = log.get(key)
    assert [revision.category for revision in card.revisions[:1]] == ["review"]
    assert row.source_ref == card.fact.source_ref
    log.close()


# --- empty day and validation ----------------------------------------------


def test_empty_day(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    summary = log.daily_summary(date(2026, 12, 8), MOSCOW)
    assert summary.evidence == ()
    assert triple(summary.user) == (0, 0, 0)
    assert triple(summary.agent) == (0, 0, 0)
    assert triple(summary.unknown) == (0, 0, 0)
    log.close()


@pytest.mark.parametrize(
    ("day", "zone"),
    [
        (datetime(2026, 12, 8, 12, 0), MOSCOW),
        ("2026-12-08", MOSCOW),
        (date(1999, 12, 31), MOSCOW),
        (date(2100, 1, 1), MOSCOW),
        (date(2026, 12, 8), "Mars/Base"),
        (date(2026, 12, 8), "posix/UTC"),
        (date(2026, 12, 8), None),
        (None, MOSCOW),
    ],
)
def test_invalid_request(tmp_path: Path, day: object, zone: object) -> None:
    log = EventLog.open(tmp_path / "log.db")
    with pytest.raises(ValidationError) as excinfo:
        log.daily_summary(day, zone)  # type: ignore[arg-type]
    assert str(excinfo.value) == "invalid_input"
    log.close()


def test_allowed_day_range_boundaries(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    assert log.daily_summary(date(2000, 1, 1), MOSCOW).evidence == ()
    assert log.daily_summary(date(2099, 12, 31), MOSCOW).evidence == ()
    log.close()


def test_closed_checked_before_arguments(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    log.close()
    with pytest.raises(ClosedError) as excinfo:
        log.daily_summary(None, None)  # type: ignore[arg-type]
    assert str(excinfo.value) == "closed"


def test_no_side_files_after_close(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    log.put(event("manual", "m1", "src://manual/m1", utc_moment(2026, 12, 8, 9), "user", "manual.note", timezone="UTC"))
    log.daily_summary(date(2026, 12, 8), "UTC")
    log.close()
    names = {path.name for path in tmp_path.iterdir()}
    assert names == {"log.db"}
