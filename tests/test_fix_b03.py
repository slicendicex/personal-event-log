"""B-03 regressions: keys compare with binary, case-sensitive collation."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from personal_event_log import EventLog, Key, NotFoundError, Revision

from fixplan_helpers import (
    assert_schema_rejected,
    make_event,
    make_reference,
    object_sql,
    rebuild,
)

START = int(datetime(2026, 12, 8, tzinfo=timezone.utc).timestamp())


def _nocase(sql: str, column: str) -> str:
    return sql.replace(
        f"{column} TEXT NOT NULL COLLATE BINARY",
        f"{column} TEXT NOT NULL COLLATE NOCASE",
    )


@pytest.mark.parametrize(
    ("table", "column"),
    [
        ("events", "source"),
        ("events", "source_event_id"),
        ("category_revisions", "source"),
        ("category_revisions", "source_event_id"),
    ],
)
def test_case_insensitive_key_component_is_rejected(
    tmp_path: Path, table: str, column: str
) -> None:
    path = tmp_path / "log.db"
    make_reference(path)
    rebuild(path, {table: _nocase(object_sql(path, table), column)})
    assert_schema_rejected(path)


@pytest.mark.parametrize("table", ["events", "category_revisions"])
@pytest.mark.parametrize("collation", ["NOCASE", "RTRIM"])
def test_nonbinary_column_collation_is_rejected_even_with_binary_pk(
    tmp_path: Path, table: str, collation: str
) -> None:
    path = tmp_path / "log.db"
    make_reference(path)
    original = object_sql(path, table)
    ddl = original.replace(
        "source_event_id TEXT NOT NULL COLLATE BINARY",
        f"source_event_id TEXT NOT NULL COLLATE {collation}",
    ).replace(
        "PRIMARY KEY (source, source_event_id",
        "PRIMARY KEY (source, source_event_id COLLATE BINARY",
    )
    assert f"NOT NULL COLLATE {collation}" in ddl
    assert "PRIMARY KEY (source, source_event_id COLLATE BINARY" in ddl
    rebuild(path, {table: ddl})
    assert_schema_rejected(path)


def test_default_binary_collation_is_accepted(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    make_reference(path)
    overrides = {
        name: object_sql(path, name).replace(" COLLATE BINARY", "")
        for name in ("events", "category_revisions")
    }
    rebuild(path, overrides)

    log = EventLog.open(path)
    assert log.put(make_event()) == "inserted"
    log.close()


def test_keys_remain_case_sensitive_on_supported_schema(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    make_reference(path)
    log = EventLog.open(path)

    lower = make_event(
        source_event_id="a", source_ref="src://manual/a", started_at_s=START
    )
    upper = make_event(
        source_event_id="A", source_ref="src://manual/A", started_at_s=START
    )
    assert log.put(lower) == "inserted"
    with pytest.raises(NotFoundError):
        log.get(Key(source="manual", source_event_id="A"))

    assert log.put(upper) == "inserted"
    assert (
        log.set_category(
            Key(source="manual", source_event_id="A"),
            "review",
            expected_revision=0,
        )
        == Revision(1, "review")
    )

    card_lower = log.get(Key(source="manual", source_event_id="a"))
    card_upper = log.get(Key(source="manual", source_event_id="A"))
    assert card_lower.revisions == ()
    assert card_upper.revisions == (Revision(1, "review"),)
    assert card_upper.effective_category == "review"

    summary = log.daily_summary(date(2026, 12, 8), "UTC")
    assert [row.key.source_event_id for row in summary.evidence] == ["A", "a"]
    assert (summary.evidence[0].category, summary.evidence[0].category_revision) == (
        "review",
        1,
    )
    assert (summary.evidence[1].category, summary.evidence[1].category_revision) == (
        "other",
        0,
    )
    log.close()
