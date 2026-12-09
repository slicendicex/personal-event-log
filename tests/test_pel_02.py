"""Developer tests for PEL-02: SQLite lifecycle, atomic put and conflicts."""

from __future__ import annotations

import dataclasses
import multiprocessing
import sqlite3
import threading
import time
from pathlib import Path

import pytest

from personal_event_log import (
    BusyError,
    ClosedError,
    Event,
    EventConflictError,
    EventLog,
    EventLogError,
    SchemaError,
    StorageError,
    ValidationError,
)

APPLICATION_ID = 0x50454C31

EVENT_FIELDS = (
    "source",
    "source_event_id",
    "started_at_s",
    "timezone",
    "actor",
    "event_type",
    "project",
    "summary",
    "source_ref",
    "duration_s",
    "duration_basis",
    "run_id",
)


def make_event(**overrides: object) -> Event:
    fields: dict[str, object] = {
        "source": "manual",
        "source_event_id": "m1",
        "started_at_s": 1_765_152_000,
        "timezone": "Europe/Moscow",
        "actor": "user",
        "event_type": "manual.note",
        "project": None,
        "summary": "Разбор ошибок импорта",
        "source_ref": "src://manual/m1",
        "duration_s": None,
        "duration_basis": None,
        "run_id": None,
    }
    fields.update(overrides)
    return Event(**fields)


def raw_rows(path: Path) -> list[tuple]:
    connection = sqlite3.connect(str(path))
    try:
        return connection.execute(
            "SELECT source, source_event_id, started_at_s, timezone, actor,"
            " event_type, project, summary, source_ref, duration_s,"
            " duration_basis, run_id FROM events"
        ).fetchall()
    finally:
        connection.close()


def event_values(event: Event) -> tuple:
    return tuple(getattr(event, name) for name in EVENT_FIELDS)


def markers(path: Path) -> tuple[int, int]:
    connection = sqlite3.connect(str(path))
    try:
        return (
            int(connection.execute("PRAGMA application_id").fetchone()[0]),
            int(connection.execute("PRAGMA user_version").fetchone()[0]),
        )
    finally:
        connection.close()


# --- open / markers ---------------------------------------------------------


def test_new_file_gets_v1_markers(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    log = EventLog.open(path)
    log.close()
    assert path.exists()
    assert markers(path) == (APPLICATION_ID, 1)
    connection = sqlite3.connect(str(path))
    try:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    finally:
        connection.close()
    assert {"events", "category_revisions"} <= tables


def test_zero_length_file_initializes(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    path.touch()
    EventLog.open(path).close()
    assert markers(path) == (APPLICATION_ID, 1)


def test_empty_formatted_sqlite_initializes(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    sqlite3.connect(str(path)).close()
    assert markers(path) == (0, 0)
    EventLog.open(path).close()
    assert markers(path) == (APPLICATION_ID, 1)


def test_reopening_preserves_content(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    log = EventLog.open(path)
    assert log.put(make_event()) == "inserted"
    log.close()
    reopened = EventLog.open(path)
    assert reopened.put(make_event()) == "duplicate"
    reopened.close()
    assert raw_rows(path) == [event_values(make_event())]


@pytest.mark.parametrize("target", [":memory:", "file:database.db?mode=rwc"])
def test_rejects_memory_and_uri(target: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        EventLog.open(Path(target))
    assert str(excinfo.value) == "invalid_input"


def test_rejects_string_path(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        EventLog.open(str(tmp_path / "log.db"))  # type: ignore[arg-type]


def test_rejects_directory(tmp_path: Path) -> None:
    with pytest.raises(StorageError) as excinfo:
        EventLog.open(tmp_path)
    assert str(excinfo.value) == "storage_error"


def test_rejects_missing_parent_directory(tmp_path: Path) -> None:
    with pytest.raises(StorageError):
        EventLog.open(tmp_path / "absent" / "log.db")


# --- schema rejection -------------------------------------------------------


def _assert_schema_rejected(path: Path) -> None:
    before = path.read_bytes()
    with pytest.raises(SchemaError) as excinfo:
        EventLog.open(path)
    assert str(excinfo.value) == "unsupported_schema"
    assert path.read_bytes() == before


def test_rejects_newer_version(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    EventLog.open(path).close()
    connection = sqlite3.connect(str(path))
    connection.execute("PRAGMA user_version = 2")
    connection.close()
    _assert_schema_rejected(path)


def test_rejects_foreign_application_id(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    connection = sqlite3.connect(str(path))
    connection.execute("PRAGMA application_id = 0x12345678")
    connection.execute("PRAGMA user_version = 1")
    connection.close()
    _assert_schema_rejected(path)


def test_rejects_v1_markers_without_structure(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    connection = sqlite3.connect(str(path))
    connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
    connection.execute("PRAGMA user_version = 1")
    connection.commit()
    connection.close()
    _assert_schema_rejected(path)


def test_rejects_v1_markers_with_incompatible_events(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    connection = sqlite3.connect(str(path))
    connection.execute("CREATE TABLE events (source TEXT, source_event_id TEXT)")
    connection.execute("CREATE TABLE category_revisions (source TEXT)")
    connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
    connection.execute("PRAGMA user_version = 1")
    connection.commit()
    connection.close()
    _assert_schema_rejected(path)


def test_rejects_zero_markers_with_objects(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    connection = sqlite3.connect(str(path))
    connection.execute("CREATE TABLE foreign_table (value TEXT)")
    connection.commit()
    connection.close()
    _assert_schema_rejected(path)


def test_rejects_plain_text_file(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    payload = b"this is not a sqlite database"
    path.write_bytes(payload)
    with pytest.raises(StorageError) as excinfo:
        EventLog.open(path)
    assert str(excinfo.value) == "storage_error"
    assert path.read_bytes() == payload


# --- put --------------------------------------------------------------------


def test_put_inserts_before_return(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    log = EventLog.open(path)
    assert log.put(make_event()) == "inserted"
    assert raw_rows(path) == [event_values(make_event())]
    log.close()


def test_duplicate_after_reopen(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    EventLog.open(path).close()
    log = EventLog.open(path)
    assert log.put(make_event()) == "inserted"
    log.close()
    log = EventLog.open(path)
    assert log.put(make_event()) == "duplicate"
    log.close()
    assert len(raw_rows(path)) == 1


def test_same_id_in_different_sources(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    assert log.put(make_event()) == "inserted"
    assert (
        log.put(
            make_event(
                source="vscode",
                source_ref="src://vscode/m1",
                event_type="editor.active",
            )
        )
        == "inserted"
    )
    assert len(raw_rows(tmp_path / "log.db")) == 2
    log.close()


def test_ids_are_case_sensitive(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    assert log.put(make_event(source_event_id="Alpha-1", source_ref="src://manual/Alpha-1")) == "inserted"
    assert log.put(make_event(source_event_id="alpha-1", source_ref="src://manual/alpha-1")) == "inserted"
    assert len(raw_rows(tmp_path / "log.db")) == 2
    log.close()


def test_shared_reference_is_allowed(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    assert log.put(make_event()) == "inserted"
    assert (
        log.put(
            make_event(
                source="github",
                source_event_id="g1",
                source_ref="https://github.com/example/demo/pull/17",
                event_type="git.commit",
            )
        )
        == "inserted"
    )
    assert (
        log.put(
            make_event(
                source="github",
                source_event_id="g2",
                source_ref="https://github.com/example/demo/pull/17",
                event_type="github.review",
            )
        )
        == "inserted"
    )
    assert len(raw_rows(tmp_path / "log.db")) == 3
    log.close()


@pytest.mark.parametrize(
    ("stored", "changed"),
    [
        (make_event(), dataclasses.replace(make_event(), summary="Другое описание")),
        (make_event(), dataclasses.replace(make_event(), started_at_s=1_765_152_001)),
        (make_event(), dataclasses.replace(make_event(), timezone="UTC")),
        (make_event(), dataclasses.replace(make_event(), actor="unknown")),
        (make_event(), dataclasses.replace(make_event(), event_type="manual.edit")),
        (make_event(), dataclasses.replace(make_event(), project="demo")),
        (
            make_event(source="vscode", source_ref="src://vscode/m1", event_type="editor.active"),
            make_event(source="vscode", source_ref="src://vscode/other", event_type="editor.active"),
        ),
        (
            make_event(duration_s=60, duration_basis="measured"),
            make_event(duration_s=61, duration_basis="measured"),
        ),
        (
            make_event(duration_s=60, duration_basis="measured"),
            make_event(duration_s=60, duration_basis="declared"),
        ),
        (
            make_event(actor="agent", run_id="r1"),
            make_event(actor="agent", run_id="r2"),
        ),
    ],
)
def test_conflict_on_any_field_difference(
    tmp_path: Path, stored: Event, changed: Event
) -> None:
    path = tmp_path / "log.db"
    log = EventLog.open(path)
    assert log.put(stored) == "inserted"
    with pytest.raises(EventConflictError) as excinfo:
        log.put(changed)
    assert str(excinfo.value) == "event_conflict"
    assert raw_rows(path) == [event_values(stored)]
    log.close()


def test_invalid_input_wins_over_conflict(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    log = EventLog.open(path)
    assert log.put(make_event()) == "inserted"
    with pytest.raises(ValidationError) as excinfo:
        log.put(make_event(summary=" "))
    assert str(excinfo.value) == "invalid_input"
    assert raw_rows(path) == [event_values(make_event())]
    log.close()


def test_invalid_input_is_not_stored(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    log = EventLog.open(path)
    with pytest.raises(ValidationError):
        log.put(make_event(duration_s=-1, duration_basis="measured"))
    assert raw_rows(path) == []
    log.close()


# --- close ------------------------------------------------------------------


def test_double_close_is_allowed(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    assert log.close() is None
    assert log.close() is None


def test_put_after_close(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    log.close()
    with pytest.raises(ClosedError) as excinfo:
        log.put(None)  # type: ignore[arg-type]
    assert str(excinfo.value) == "closed"


def test_errors_share_base_class() -> None:
    for error in (EventConflictError, ClosedError, SchemaError, BusyError, StorageError):
        assert issubclass(error, EventLogError)


# --- concurrency ------------------------------------------------------------


def _thread_put(path: str, barrier: threading.Barrier, results: list[str], lock: threading.Lock) -> None:
    log = EventLog.open(Path(path))
    try:
        barrier.wait()
        outcome = log.put(make_event())
    finally:
        log.close()
    with lock:
        results.append(outcome)


def test_concurrent_threads(tmp_path: Path) -> None:
    path = str(tmp_path / "log.db")
    EventLog.open(Path(path)).close()
    barrier = threading.Barrier(2)
    results: list[str] = []
    lock = threading.Lock()
    threads = [
        threading.Thread(target=_thread_put, args=(path, barrier, results, lock))
        for _ in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(results) == ["duplicate", "inserted"]
    assert len(raw_rows(Path(path))) == 1


def _process_put(path: str, barrier, queue) -> None:
    log = EventLog.open(Path(path))
    try:
        barrier.wait()
        queue.put(log.put(make_event()))
    finally:
        log.close()


def test_concurrent_processes(tmp_path: Path) -> None:
    path = str(tmp_path / "log.db")
    EventLog.open(Path(path)).close()
    context = multiprocessing.get_context("fork")
    barrier = context.Barrier(2)
    queue = context.Queue()
    processes = [
        context.Process(target=_process_put, args=(path, barrier, queue))
        for _ in range(2)
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(timeout=30)
    assert [process.exitcode for process in processes] == [0, 0]
    results = [queue.get(timeout=5) for _ in range(2)]
    assert sorted(results) == ["duplicate", "inserted"]
    assert len(raw_rows(Path(path))) == 1


def test_busy_lock_times_out_and_retry_inserts(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    log = EventLog.open(path)
    blocker = sqlite3.connect(str(path), isolation_level=None)
    blocker.execute("BEGIN IMMEDIATE")
    try:
        started = time.monotonic()
        with pytest.raises(BusyError) as excinfo:
            log.put(make_event())
        elapsed = time.monotonic() - started
        assert str(excinfo.value) == "store_busy"
        assert 4.75 <= elapsed <= 7.5
        reader = sqlite3.connect(str(path))
        try:
            assert reader.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0
        finally:
            reader.close()
    finally:
        blocker.execute("COMMIT")
        blocker.close()
    assert log.put(make_event()) == "inserted"
    assert log.put(make_event()) == "duplicate"
    assert len(raw_rows(path)) == 1
    log.close()
