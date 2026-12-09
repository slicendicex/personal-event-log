"""B-04 regressions: index metadata is read safely for any valid name."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from personal_event_log import EventLog, Key

from fixplan_helpers import (
    assert_schema_rejected,
    make_event,
    make_reference,
    object_sql,
    rebuild,
)

START = int(datetime(2026, 12, 8, 12, tzinfo=timezone.utc).timestamp())


def _exercise(path: Path) -> None:
    log = EventLog.open(path)
    event = make_event(started_at_s=START, timezone="UTC")
    assert log.put(event) == "inserted"
    assert log.get(Key(source="manual", source_event_id="m1")).fact == event
    summary = log.daily_summary(date(2026, 12, 8), "UTC")
    assert [row.key.source_event_id for row in summary.evidence] == ["m1"]
    log.close()


@pytest.mark.parametrize(
    "index_sql",
    [
        'CREATE INDEX "events by time" ON events (started_at_s)',
        'CREATE INDEX "events""by""time" ON events (started_at_s)',
        'CREATE INDEX "events by ""time""" ON events (started_at_s)',
        """CREATE INDEX "events' ""time""; --" ON events (started_at_s)""",
    ],
)
def test_index_with_arbitrary_valid_name_opens(
    tmp_path: Path, index_sql: str
) -> None:
    path = tmp_path / "log.db"
    make_reference(path)
    rebuild(path, {"events_started_at_s": index_sql})
    _exercise(path)


def test_unrelated_tricky_index_does_not_block_open(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    make_reference(path)
    rebuild(
        path,
        {},
        extra=('CREATE INDEX "events ""extra""" ON events (project)',),
    )
    _exercise(path)


@pytest.mark.parametrize("table", ["pragma_index_list", "pragma_index_xinfo"])
def test_table_with_pragma_name_does_not_block_open(
    tmp_path: Path, table: str
) -> None:
    path = tmp_path / "log.db"
    make_reference(path)
    rebuild(path, {}, extra=(f"CREATE TABLE {table} (extra TEXT)",))
    _exercise(path)


def test_original_index_name_still_opens(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    make_reference(path)
    rebuild(path, {"events_started_at_s": object_sql(path, "events_started_at_s")})
    _exercise(path)


def test_wrong_index_columns_are_still_rejected(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    make_reference(path)
    rebuild(
        path,
        {"events_started_at_s": "CREATE INDEX events_started_at_s ON events (actor)"},
    )
    assert_schema_rejected(path)
