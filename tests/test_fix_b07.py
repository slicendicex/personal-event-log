"""B-07 regressions: column declaration order is not part of schema v1."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from personal_event_log import EventLog, Key, Revision

from fixplan_helpers import (
    assert_schema_rejected,
    make_event,
    make_reference,
    object_sql,
    rebuild,
)

START = int(datetime(2026, 12, 8, 12, tzinfo=timezone.utc).timestamp())


def _swapped_columns(path: Path) -> dict[str, str]:
    events = object_sql(path, "events").replace(
        "    actor TEXT NOT NULL,\n    event_type TEXT NOT NULL,",
        "    event_type TEXT NOT NULL,\n    actor TEXT NOT NULL,",
    )
    revisions = object_sql(path, "category_revisions").replace(
        "    revision INTEGER NOT NULL,\n    category TEXT,",
        "    category TEXT,\n    revision INTEGER NOT NULL,",
    )
    return {"events": events, "category_revisions": revisions}


def _exercise(path: Path) -> None:
    log = EventLog.open(path)
    event = make_event(started_at_s=START, timezone="UTC")
    key = Key(source="manual", source_event_id="m1")
    assert log.put(event) == "inserted"
    assert log.get(key).fact == event
    assert log.set_category(key, "review", expected_revision=0) == Revision(1, "review")
    summary = log.daily_summary(date(2026, 12, 8), "UTC")
    assert [row.key.source_event_id for row in summary.evidence] == ["m1"]
    assert summary.evidence[0].category == "review"
    log.close()


@pytest.mark.parametrize(
    "tables",
    [("events",), ("category_revisions",), ("events", "category_revisions")],
)
def test_reordered_non_key_columns_are_accepted(
    tmp_path: Path, tables: tuple[str, ...]
) -> None:
    path = tmp_path / "log.db"
    make_reference(path)
    reordered = _swapped_columns(path)
    rebuild(path, {table: reordered[table] for table in tables})
    _exercise(path)


def test_table_named_pragma_table_info_does_not_block_open(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    make_reference(path)
    rebuild(path, {}, extra=("CREATE TABLE pragma_table_info (extra TEXT)",))
    _exercise(path)


@pytest.mark.parametrize(
    ("table", "old", "new"),
    [
        ("events", "actor TEXT NOT NULL", "actor INTEGER NOT NULL"),
        ("events", "project TEXT,", "project TEXT NOT NULL,"),
        (
            "events",
            "PRIMARY KEY (source, source_event_id)",
            "PRIMARY KEY (source_event_id, source)",
        ),
        (
            "category_revisions",
            "PRIMARY KEY (source, source_event_id, revision)",
            "PRIMARY KEY (source_event_id, source, revision)",
        ),
    ],
)
def test_incompatible_columns_or_key_order_are_rejected(
    tmp_path: Path, table: str, old: str, new: str
) -> None:
    path = tmp_path / "log.db"
    make_reference(path)
    rebuilt = object_sql(path, table).replace(old, new)
    assert rebuilt != object_sql(path, table)
    rebuild(path, {table: rebuilt})
    assert_schema_rejected(path)
