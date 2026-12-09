"""B-05 regressions: uniqueness on started_at_s is not part of schema v1."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from personal_event_log import EventLog, Key

from fixplan_helpers import (
    assert_schema_rejected,
    make_event,
    make_reference,
    rebuild,
)

START = int(datetime(2026, 12, 8, 12, tzinfo=timezone.utc).timestamp())
UNIQUE_SQL = "CREATE UNIQUE INDEX events_started_at_s ON events (started_at_s)"


def test_unique_started_at_index_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    make_reference(path)
    rebuild(path, {"events_started_at_s": UNIQUE_SQL})
    assert_schema_rejected(path)


def test_unique_index_next_to_plain_index_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    make_reference(path)
    rebuild(
        path,
        {"events_started_at_s": UNIQUE_SQL},
        extra=("CREATE INDEX events_started_at_plain ON events (started_at_s)",),
    )
    assert_schema_rejected(path)


@pytest.mark.parametrize("expression", ["+started_at_s", "started_at_s + 0"])
def test_unique_time_expression_next_to_plain_index_is_rejected(
    tmp_path: Path, expression: str
) -> None:
    path = tmp_path / "log.db"
    make_reference(path)
    rebuild(path, {}, extra=(f"CREATE UNIQUE INDEX extra ON events ({expression})",))
    assert_schema_rejected(path)


@pytest.mark.parametrize(
    "extra",
    [
        (),
        ("CREATE INDEX extra ON events (+started_at_s)",),
        ("CREATE UNIQUE INDEX extra ON events (started_at_s, source_event_id, source)",),
    ],
)
def test_plain_index_allows_two_facts_at_the_same_start(
    tmp_path: Path, extra: tuple[str, ...]
) -> None:
    path = tmp_path / "log.db"
    make_reference(path)
    if extra:
        rebuild(path, {}, extra=extra)
    log = EventLog.open(path)

    second = make_event(
        source_event_id="b",
        source_ref="src://manual/b",
        started_at_s=START,
        timezone="UTC",
    )
    first = make_event(
        source_event_id="a",
        source_ref="src://manual/a",
        started_at_s=START,
        timezone="UTC",
    )
    assert log.put(second) == "inserted"
    assert log.put(first) == "inserted"

    assert log.get(Key(source="manual", source_event_id="a")).fact == first
    assert log.get(Key(source="manual", source_event_id="b")).fact == second

    summary = log.daily_summary(date(2026, 12, 8), "UTC")
    assert [row.key.source_event_id for row in summary.evidence] == ["a", "b"]
    assert summary.user.event_count == 2
    log.close()
