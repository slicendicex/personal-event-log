"""B-08 regressions: binding failures roll back and surface StorageError."""

from __future__ import annotations

import sqlite3
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

import pytest

from personal_event_log import (
    BusyError,
    EventConflictError,
    EventLog,
    Key,
    NotFoundError,
    Revision,
    RevisionConflictError,
    StorageError,
)

from fixplan_helpers import make_event

START = int(datetime(2026, 12, 8, 12, tzinfo=timezone.utc).timestamp())


@pytest.fixture(
    params=[
        ValueError,
        sqlite3.OperationalError,
        EventConflictError,
        NotFoundError,
        RevisionConflictError,
    ],
)
def failing_str(request: pytest.FixtureRequest) -> Iterator[type[str]]:
    class FailingStr(str):
        pass

    def fail(_value: object) -> None:
        if request.param is sqlite3.OperationalError:
            raise sqlite3.OperationalError("adapter failure: busy")
        if request.param is not ValueError:
            raise request.param()
        raise ValueError("adapter failure")

    sqlite3.register_adapter(FailingStr, fail)
    try:
        yield FailingStr
    finally:
        del sqlite3.adapters[(FailingStr, sqlite3.PrepareProtocol)]


def _count_events(path: Path) -> int:
    connection = sqlite3.connect(str(path))
    try:
        return int(connection.execute("SELECT COUNT(*) FROM events").fetchone()[0])
    finally:
        connection.close()


def _revision_count(path: Path) -> int:
    connection = sqlite3.connect(str(path))
    try:
        return int(
            connection.execute("SELECT COUNT(*) FROM category_revisions").fetchone()[0]
        )
    finally:
        connection.close()


def test_put_binding_failure_rolls_back_and_recovers(
    tmp_path: Path, failing_str: type[str]
) -> None:
    path = tmp_path / "log.db"
    log = EventLog.open(path)
    event = make_event(summary=failing_str("секретное описание"))

    with pytest.raises(StorageError) as excinfo:
        log.put(event)
    assert str(excinfo.value) == "storage_error"
    rendered = "".join(traceback.format_exception(excinfo.value))
    assert "adapter failure" not in rendered
    assert "секретное описание" not in rendered
    assert excinfo.value.__suppress_context__

    assert log._connection is not None
    assert log._connection.in_transaction is False
    assert _count_events(path) == 0

    assert log.put(make_event()) == "inserted"
    assert log.put(make_event()) == "duplicate"
    assert _count_events(path) == 1
    log.close()


def test_set_category_binding_failure_rolls_back_and_recovers(
    tmp_path: Path, failing_str: type[str]
) -> None:
    path = tmp_path / "log.db"
    log = EventLog.open(path)
    key = Key(source="manual", source_event_id="m1")
    assert log.put(make_event(started_at_s=START)) == "inserted"

    with pytest.raises(StorageError) as excinfo:
        log.set_category(
            key, failing_str("review"), expected_revision=0  # type: ignore[arg-type]
        )
    assert str(excinfo.value) == "storage_error"
    rendered = "".join(traceback.format_exception(excinfo.value))
    assert "adapter failure" not in rendered
    assert excinfo.value.__suppress_context__
    assert log._connection is not None
    assert log._connection.in_transaction is False
    assert _revision_count(path) == 0
    assert log.get(key).revisions == ()

    assert log.set_category(key, "review", expected_revision=0) == Revision(1, "review")
    assert _revision_count(path) == 1
    log.close()


def test_busy_commit_is_reported_and_rolled_back(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    log = EventLog.open(path)

    reader = sqlite3.connect(str(path), isolation_level=None)
    reader.execute("BEGIN")
    reader.execute("SELECT COUNT(*) FROM events").fetchone()

    started = time.monotonic()
    try:
        with pytest.raises(BusyError) as excinfo:
            log.put(make_event(started_at_s=START))
        elapsed = time.monotonic() - started
        assert str(excinfo.value) == "store_busy"
        assert elapsed >= 4.75
    finally:
        reader.execute("COMMIT")
        reader.close()

    assert log._connection is not None
    assert log._connection.in_transaction is False
    assert _count_events(path) == 0
    assert log.put(make_event(started_at_s=START)) == "inserted"
    log.close()
