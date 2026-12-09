"""B-06 regressions: revisions use one composite foreign key on (source, id)."""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone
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
_COMPOSITE = re.compile(
    r",\s*FOREIGN KEY \(source, source_event_id\)\s*"
    r"REFERENCES events \(source, source_event_id\)"
)


def _two_separate_fks(sql: str) -> str:
    return _COMPOSITE.sub(
        ", FOREIGN KEY (source) REFERENCES events (source),"
        " FOREIGN KEY (source_event_id) REFERENCES events (source_event_id)",
        sql,
    )


def _without_fk(sql: str) -> str:
    return _COMPOSITE.sub("", sql)


def test_two_separate_foreign_keys_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    make_reference(path)
    rebuild(
        path,
        {"category_revisions": _two_separate_fks(object_sql(path, "category_revisions"))},
    )
    assert_schema_rejected(path)


def test_missing_foreign_key_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    make_reference(path)
    rebuild(
        path,
        {"category_revisions": _without_fk(object_sql(path, "category_revisions"))},
    )
    assert_schema_rejected(path)


def test_implicit_parent_key_uses_primary_key_order(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    make_reference(path)
    ddl = _COMPOSITE.sub(
        ", FOREIGN KEY (source_event_id, source) REFERENCES events",
        object_sql(path, "category_revisions"),
    )
    rebuild(path, {"category_revisions": ddl})
    assert_schema_rejected(path)


@pytest.mark.parametrize("variant", ["explicit", "implicit", "pragma_name"])
def test_composite_foreign_key_works_and_is_enabled(
    tmp_path: Path, variant: str
) -> None:
    path = tmp_path / "log.db"
    make_reference(path)
    if variant == "implicit":
        ddl = _COMPOSITE.sub(
            ", FOREIGN KEY (source, source_event_id) REFERENCES events",
            object_sql(path, "category_revisions"),
        )
        rebuild(path, {"category_revisions": ddl})
    elif variant == "pragma_name":
        rebuild(path, {}, extra=("CREATE TABLE pragma_foreign_key_list (extra TEXT)",))

    log = EventLog.open(path)
    assert log._connection is not None
    assert log._connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1

    assert log.put(make_event(started_at_s=START)) == "inserted"
    assert (
        log.set_category(
            Key(source="manual", source_event_id="m1"),
            "review",
            expected_revision=0,
        )
        == Revision(1, "review")
    )
    with pytest.raises(sqlite3.IntegrityError) as excinfo:
        log._connection.execute(
            "INSERT INTO category_revisions VALUES ('manual', 'absent', 1, 'review')"
        )
    assert excinfo.value.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_FOREIGNKEY
    log.close()

    connection = sqlite3.connect(str(path))
    try:
        assert connection.execute(
            "SELECT revision, category FROM category_revisions"
        ).fetchall() == [(1, "review")]
    finally:
        connection.close()
