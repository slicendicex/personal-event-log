"""B-02 regressions: re-check the candidate file under the init lock."""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

import pytest

import personal_event_log.storage as storage
from personal_event_log import (
    BusyError,
    EventLog,
    EventLogError,
    Key,
    Revision,
    SchemaError,
)
from personal_event_log.schema import APPLICATION_ID, USER_VERSION

from fixplan_helpers import make_event, markers


def _open_in_thread(path: Path):
    outcome: list[object] = []

    def worker() -> None:
        try:
            log = EventLog.open(path)
        except BaseException as error:
            outcome.append(error)
        else:
            log.close()
            outcome.append(True)

    thread = threading.Thread(target=worker)
    thread.start()
    return thread, outcome


def test_two_peers_initializing_together_both_succeed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "log.db"
    original = storage.initialize
    barrier = threading.Barrier(2)

    def wrapped(connection: sqlite3.Connection) -> None:
        barrier.wait(timeout=10)
        original(connection)

    monkeypatch.setattr(storage, "initialize", wrapped)

    results: list[object] = []
    lock = threading.Lock()

    def worker() -> None:
        try:
            log = EventLog.open(path)
        except BaseException as error:
            with lock:
                results.append(error)
        else:
            with lock:
                results.append(True)
            log.close()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert results == [True, True]
    assert markers(path) == (APPLICATION_ID, USER_VERSION)
    connection = sqlite3.connect(str(path))
    try:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert {"events", "category_revisions"} <= tables
    finally:
        connection.close()


def test_peer_sees_fact_and_revision_written_before_recheck(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "log.db"
    original = storage.initialize
    reached = threading.Event()
    release = threading.Event()

    def wrapped(connection: sqlite3.Connection) -> None:
        if threading.current_thread().name == "second":
            reached.set()
            assert release.wait(timeout=15)
        original(connection)

    monkeypatch.setattr(storage, "initialize", wrapped)
    outcome: list[object] = []

    def second() -> None:
        try:
            log = EventLog.open(path)
        except BaseException as error:
            outcome.append(error)
        else:
            log.close()
            outcome.append(True)

    thread = threading.Thread(target=second, name="second")
    thread.start()
    assert reached.wait(timeout=15)

    first = EventLog.open(path)
    assert first.put(make_event()) == "inserted"
    assert first.set_category(
        Key(source="manual", source_event_id="m1"),
        "review",
        expected_revision=0,
    ) == Revision(1, "review")
    first.close()

    release.set()
    thread.join(timeout=30)
    assert outcome == [True]

    reopened = EventLog.open(path)
    assert reopened.put(make_event()) == "duplicate"
    view = reopened.get(Key(source="manual", source_event_id="m1"))
    assert view.revisions == (Revision(1, "review"),)
    reopened.close()


def test_version_change_after_snapshot_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "log.db"
    original = storage.initialize
    reached = threading.Event()
    release = threading.Event()

    def wrapped(connection: sqlite3.Connection) -> None:
        reached.set()
        assert release.wait(timeout=15)
        original(connection)

    monkeypatch.setattr(storage, "initialize", wrapped)
    thread, outcome = _open_in_thread(path)
    assert reached.wait(timeout=15)

    connection = sqlite3.connect(str(path))
    connection.execute("PRAGMA user_version = 2")
    connection.commit()
    connection.close()
    before = path.read_bytes()

    release.set()
    thread.join(timeout=30)

    assert len(outcome) == 1 and isinstance(outcome[0], SchemaError)
    assert str(outcome[0]) == "unsupported_schema"
    assert path.read_bytes() == before
    assert markers(path) == (0, 2)


def test_application_table_after_snapshot_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "log.db"
    original = storage.initialize
    reached = threading.Event()
    release = threading.Event()

    def wrapped(connection: sqlite3.Connection) -> None:
        reached.set()
        assert release.wait(timeout=15)
        original(connection)

    monkeypatch.setattr(storage, "initialize", wrapped)
    thread, outcome = _open_in_thread(path)
    assert reached.wait(timeout=15)

    connection = sqlite3.connect(str(path))
    connection.execute("CREATE TABLE foreign_table (value TEXT)")
    connection.commit()
    connection.close()
    before = path.read_bytes()

    release.set()
    thread.join(timeout=30)

    assert len(outcome) == 1 and isinstance(outcome[0], SchemaError)
    assert path.read_bytes() == before


def test_external_lock_released_within_wait_lets_open_finish(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    blocker = sqlite3.connect(str(path), isolation_level=None)
    blocker.execute("BEGIN IMMEDIATE")

    thread, outcome = _open_in_thread(path)
    time.sleep(0.3)
    blocker.execute("COMMIT")
    blocker.close()
    thread.join(timeout=30)

    assert outcome == [True]
    assert markers(path) == (APPLICATION_ID, USER_VERSION)


def test_external_lock_held_beyond_wait_gives_busy_then_recovers(
    tmp_path: Path,
) -> None:
    path = tmp_path / "log.db"
    blocker = sqlite3.connect(str(path), isolation_level=None)
    blocker.execute("BEGIN IMMEDIATE")

    started = time.monotonic()
    thread, outcome = _open_in_thread(path)
    thread.join(timeout=30)
    elapsed = time.monotonic() - started

    try:
        assert len(outcome) == 1
        assert isinstance(outcome[0], BusyError)
        assert isinstance(outcome[0], EventLogError)
        assert str(outcome[0]) == "store_busy"
        assert elapsed >= 4.75
    finally:
        blocker.execute("COMMIT")
        blocker.close()

    EventLog.open(path).close()
    assert markers(path) == (APPLICATION_ID, USER_VERSION)
