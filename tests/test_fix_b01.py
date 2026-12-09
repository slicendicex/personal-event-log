"""B-01 regressions: the open decision uses one consistent snapshot."""

from __future__ import annotations

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest

import personal_event_log.storage as storage
from personal_event_log import EventLog
from personal_event_log.schema import APPLICATION_ID, USER_VERSION

from fixplan_helpers import markers


@pytest.mark.parametrize("pause_after", ["application_id", "both_markers"])
def test_open_keeps_a_snapshot_while_a_peer_initializes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pause_after: str
) -> None:
    path = tmp_path / "log.db"
    connect = sqlite3.connect
    read_markers = storage.read_markers
    main_thread = threading.current_thread()
    paused = threading.Event()
    resume = threading.Event()

    def pause_reader() -> None:
        paused.set()
        assert resume.wait(timeout=15), "reader was not released"

    class ReaderConnection(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            if (
                pause_after == "application_id"
                and sql == "PRAGMA user_version"
                and not paused.is_set()
            ):
                # The real application_id query has already returned on this connection.
                pause_reader()
            return super().execute(sql, parameters)

    def connect_reader(*args, **kwargs):
        if threading.current_thread() != main_thread:
            return connect(*args, factory=ReaderConnection, **kwargs)
        return connect(*args, **kwargs)

    def read_both_markers(connection: sqlite3.Connection) -> tuple[int, int]:
        result = read_markers(connection)
        if (
            pause_after == "both_markers"
            and isinstance(connection, ReaderConnection)
            and not paused.is_set()
        ):
            assert result == (0, 0)
            pause_reader()
        return result

    def open_and_close() -> None:
        EventLog.open(path).close()

    with closing(connect(path)) as keeper:
        # WAL lets the peer commit while the first connection holds its read snapshot.
        assert keeper.execute("PRAGMA journal_mode = WAL").fetchone() == ("wal",)
        assert read_markers(keeper) == (0, 0)
        monkeypatch.setattr(storage.sqlite3, "connect", connect_reader)
        monkeypatch.setattr(storage, "read_markers", read_both_markers)
        with ThreadPoolExecutor(max_workers=1) as pool:
            first = pool.submit(open_and_close)
            try:
                assert paused.wait(timeout=10), "reader did not reach the pause"
                open_and_close()
                assert markers(path) == (APPLICATION_ID, USER_VERSION)
            finally:
                resume.set()
            first.result(timeout=10)


def test_markers_and_objects_are_read_inside_one_transaction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "log.db"
    EventLog.open(path).close()
    observed: list[tuple[str, bool]] = []

    original_read = storage.read_markers
    original_objects = storage.has_application_objects

    def probe_read(connection: sqlite3.Connection):
        observed.append(("markers", connection.in_transaction))
        return original_read(connection)

    def probe_objects(connection: sqlite3.Connection) -> bool:
        observed.append(("objects", connection.in_transaction))
        return original_objects(connection)

    monkeypatch.setattr(storage, "read_markers", probe_read)
    monkeypatch.setattr(storage, "has_application_objects", probe_objects)

    EventLog.open(path).close()

    assert observed == [("markers", True), ("objects", True)]


def test_read_transaction_is_finished_before_open_returns(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    log = EventLog.open(path)
    try:
        assert log._connection is not None
        assert log._connection.in_transaction is False
    finally:
        log.close()

    other = sqlite3.connect(str(path), isolation_level=None)
    try:
        other.execute("BEGIN IMMEDIATE")
        other.execute("ROLLBACK")
    finally:
        other.close()


def test_concurrent_reopen_of_v1_never_mixes_marker_states(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    EventLog.open(path).close()

    barrier = threading.Barrier(4)
    results: list[object] = []
    lock = threading.Lock()

    def worker() -> None:
        try:
            barrier.wait()
            log = EventLog.open(path)
        except BaseException as error:  # pragma: no cover - diagnostic path
            with lock:
                results.append(error)
        else:
            log.close()
            with lock:
                results.append(True)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert results == [True] * 4
    assert markers(path) == (APPLICATION_ID, USER_VERSION)
