"""Developer tests for PEL-04: event card and manual revision history."""

from __future__ import annotations

import dataclasses
import sqlite3
import threading
import traceback
from pathlib import Path

import pytest

from personal_event_log import (
    AutoCategory,
    ClosedError,
    Event,
    EventConflictError,
    EventLog,
    EventView,
    Key,
    NotFoundError,
    Revision,
    RevisionConflictError,
    ValidationError,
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


def editor_event(**overrides: object) -> Event:
    fields: dict[str, object] = {
        "source": "vscode",
        "source_event_id": "e1",
        "source_ref": "src://vscode/e1",
        "event_type": "editor.active",
    }
    fields.update(overrides)
    return make_event(**fields)


def revision_rows(path: Path, key: Key) -> list[tuple[int, object]]:
    connection = sqlite3.connect(str(path))
    try:
        return [
            (int(number), category)
            for number, category in connection.execute(
                "SELECT revision, category FROM category_revisions"
                " WHERE source = ? AND source_event_id = ? ORDER BY revision",
                (key.source, key.source_event_id),
            )
        ]
    finally:
        connection.close()


# --- record types -----------------------------------------------------------


def test_revision_structure() -> None:
    assert [field.name for field in dataclasses.fields(Revision)] == [
        "revision",
        "category",
    ]
    revision = Revision(revision=2, category=None)
    assert revision.revision == 2
    assert revision.category is None


def test_revision_equality_and_immutability() -> None:
    assert Revision(1, "review") == Revision(1, "review")
    assert Revision(1, "review") != Revision(1, "development")
    assert Revision(1, "review") != Revision(2, "review")
    revision = Revision(1, "review")
    with pytest.raises(dataclasses.FrozenInstanceError):
        revision.category = "other"  # type: ignore[misc]
    assert revision.category == "review"


def test_eventview_structure() -> None:
    assert [field.name for field in dataclasses.fields(EventView)] == [
        "fact",
        "auto",
        "revisions",
        "effective_category",
    ]
    view = EventView(
        fact=make_event(),
        auto=AutoCategory("other", "v1.other"),
        revisions=(Revision(1, "review"),),
        effective_category="review",
    )
    assert view.fact == make_event()
    assert view.auto == AutoCategory("other", "v1.other")
    assert view.revisions == (Revision(1, "review"),)
    assert view.effective_category == "review"


def test_eventview_equality_and_immutability() -> None:
    fact = make_event()
    base = EventView(fact, AutoCategory("other", "v1.other"), (), "other")
    same = EventView(fact, AutoCategory("other", "v1.other"), (), "other")
    changed = EventView(fact, AutoCategory("other", "v1.other"), (), "review")
    assert base == same
    assert base != changed
    with pytest.raises(dataclasses.FrozenInstanceError):
        base.effective_category = "review"  # type: ignore[misc]
    assert base.effective_category == "other"


# --- get --------------------------------------------------------------------


def test_new_card(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    log = EventLog.open(path)
    event = editor_event()
    assert log.put(event) == "inserted"
    view = log.get(Key(source="vscode", source_event_id="e1"))
    assert view.fact == event
    assert view.auto == AutoCategory("development", "v1.development")
    assert view.revisions == ()
    assert view.effective_category == "development"
    log.close()


def test_correction_changes_only_effective_category(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    log = EventLog.open(path)
    event = editor_event()
    log.put(event)
    key = Key(source="vscode", source_event_id="e1")
    assert log.set_category(key, "review", expected_revision=0) == Revision(1, "review")
    view = log.get(key)
    assert view.fact == event
    assert view.auto == AutoCategory("development", "v1.development")
    assert view.revisions == (Revision(1, "review"),)
    assert view.effective_category == "review"
    log.close()


def test_repeated_category_still_appends(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    log = EventLog.open(path)
    log.put(editor_event())
    key = Key(source="vscode", source_event_id="e1")
    assert log.set_category(key, "review", expected_revision=0) == Revision(1, "review")
    assert log.set_category(key, "review", expected_revision=1) == Revision(2, "review")
    assert log.get(key).revisions == (Revision(1, "review"), Revision(2, "review"))
    log.close()


def test_removing_absent_correction_appends(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    log = EventLog.open(path)
    log.put(editor_event())
    key = Key(source="vscode", source_event_id="e1")
    assert log.set_category(key, None, expected_revision=0) == Revision(1, None)
    view = log.get(key)
    assert view.revisions == (Revision(1, None),)
    assert view.effective_category == "development"
    log.close()


def test_removal_restores_auto_category(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    log = EventLog.open(path)
    log.put(editor_event())
    key = Key(source="vscode", source_event_id="e1")
    log.set_category(key, "review", expected_revision=0)
    log.set_category(key, "review", expected_revision=1)
    assert log.set_category(key, None, expected_revision=2) == Revision(3, None)
    view = log.get(key)
    assert view.revisions == (
        Revision(1, "review"),
        Revision(2, "review"),
        Revision(3, None),
    )
    assert view.effective_category == "development"
    log.close()


def test_revision_numbering_is_per_key(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    log = EventLog.open(path)
    log.put(editor_event())
    log.put(editor_event(source_event_id="e2", source_ref="src://vscode/e2"))
    log.set_category(Key(source="vscode", source_event_id="e1"), "review", expected_revision=0)
    assert log.set_category(Key(source="vscode", source_event_id="e2"), "other", expected_revision=0) == Revision(1, "other")
    log.close()


def test_history_survives_reopen(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    log = EventLog.open(path)
    event = editor_event()
    log.put(event)
    key = Key(source="vscode", source_event_id="e1")
    log.set_category(key, "review", expected_revision=0)
    log.set_category(key, "review", expected_revision=1)
    log.set_category(key, None, expected_revision=2)
    log.close()
    reopened = EventLog.open(path)
    view = reopened.get(key)
    assert view.fact == event
    assert view.revisions == (
        Revision(1, "review"),
        Revision(2, "review"),
        Revision(3, None),
    )
    reopened.close()
    assert revision_rows(path, key) == [(1, "review"), (2, "review"), (3, None)]


def test_duplicate_put_keeps_card(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    log = EventLog.open(path)
    event = editor_event()
    log.put(event)
    key = Key(source="vscode", source_event_id="e1")
    log.set_category(key, "review", expected_revision=0)
    before = log.get(key)
    assert log.put(event) == "duplicate"
    assert log.get(key) == before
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


# --- errors -----------------------------------------------------------------


def test_missing_key(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    key = Key(source="manual", source_event_id="absent")
    with pytest.raises(NotFoundError) as excinfo:
        log.get(key)
    assert str(excinfo.value) == "event_not_found"
    with pytest.raises(NotFoundError) as excinfo:
        log.set_category(key, "review", expected_revision=0)
    assert str(excinfo.value) == "event_not_found"
    log.close()


@pytest.mark.parametrize(
    "key",
    [
        Key(source="Manual", source_event_id="m1"),
        Key(source="manual", source_event_id="m 1"),
        Key(source="manual", source_event_id="-m1"),
        ("manual", "m1"),
        None,
    ],
)
def test_invalid_key_is_rejected(tmp_path: Path, key: object) -> None:
    log = EventLog.open(tmp_path / "log.db")
    log.put(editor_event())
    with pytest.raises(ValidationError) as excinfo:
        log.get(key)  # type: ignore[arg-type]
    assert str(excinfo.value) == "invalid_input"
    with pytest.raises(ValidationError):
        log.set_category(key, "review", expected_revision=0)  # type: ignore[arg-type]
    log.close()


@pytest.mark.parametrize("category", ["priority", "Review", "", 5, True])
def test_invalid_category_is_rejected(tmp_path: Path, category: object) -> None:
    path = tmp_path / "log.db"
    log = EventLog.open(path)
    log.put(editor_event())
    key = Key(source="vscode", source_event_id="e1")
    before = log.get(key)
    with pytest.raises(ValidationError) as excinfo:
        log.set_category(key, category, expected_revision=0)  # type: ignore[arg-type]
    assert str(excinfo.value) == "invalid_input"
    assert log.get(key) == before
    assert revision_rows(path, key) == []
    log.close()


def test_invalid_category_wins_over_missing_key(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    with pytest.raises(ValidationError):
        log.set_category(Key(source="manual", source_event_id="absent"), "priority", expected_revision=0)  # type: ignore[arg-type]
    log.close()


@pytest.mark.parametrize("expected", [-1, True, 1.0, "1", None])
def test_invalid_expected_revision(tmp_path: Path, expected: object) -> None:
    path = tmp_path / "log.db"
    log = EventLog.open(path)
    log.put(editor_event())
    key = Key(source="vscode", source_event_id="e1")
    with pytest.raises(ValidationError) as excinfo:
        log.set_category(key, "review", expected_revision=expected)  # type: ignore[arg-type]
    assert str(excinfo.value) == "invalid_input"
    assert revision_rows(path, key) == []
    log.close()


def test_stale_expected_revision(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    log = EventLog.open(path)
    log.put(editor_event())
    key = Key(source="vscode", source_event_id="e1")
    log.set_category(key, "review", expected_revision=0)
    before = log.get(key)
    with pytest.raises(RevisionConflictError) as excinfo:
        log.set_category(key, "other", expected_revision=0)
    assert str(excinfo.value) == "revision_conflict"
    assert log.get(key) == before
    assert revision_rows(path, key) == [(1, "review")]
    log.close()


def test_closed_checked_before_arguments(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    log.close()
    with pytest.raises(ClosedError) as excinfo:
        log.get(None)  # type: ignore[arg-type]
    assert str(excinfo.value) == "closed"
    with pytest.raises(ClosedError):
        log.set_category(None, "priority", expected_revision=-1)  # type: ignore[arg-type]


# --- concurrency ------------------------------------------------------------


def test_concurrent_corrections(tmp_path: Path) -> None:
    path = tmp_path / "log.db"
    log = EventLog.open(path)
    log.put(editor_event())
    key = Key(source="vscode", source_event_id="e1")
    log.set_category(key, "review", expected_revision=0)
    log.close()

    barrier = threading.Barrier(2)
    outcomes: list[object] = []
    lock = threading.Lock()

    def worker(category: str) -> None:
        instance = EventLog.open(path)
        try:
            barrier.wait()
            try:
                outcome: object = instance.set_category(
                    key, category, expected_revision=1  # type: ignore[arg-type]
                )
            except RevisionConflictError as exc:
                outcome = exc
        finally:
            instance.close()
        with lock:
            outcomes.append(outcome)

    threads = [
        threading.Thread(target=worker, args=("review",)),
        threading.Thread(target=worker, args=("automation",)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    revisions = [outcome for outcome in outcomes if isinstance(outcome, Revision)]
    conflicts = [outcome for outcome in outcomes if isinstance(outcome, RevisionConflictError)]
    assert len(revisions) == 1
    assert revisions[0].revision == 2
    assert len(conflicts) == 1

    final = EventLog.open(path)
    assert final.set_category(key, None, expected_revision=2) == Revision(3, None)
    history = final.get(key).revisions
    assert [revision.revision for revision in history] == [1, 2, 3]
    final.close()


# --- no leakage -------------------------------------------------------------


def test_error_chains_carry_no_values(tmp_path: Path) -> None:
    marker = "СЕКРЕТНОЕ-ЗНАЧЕНИЕ-987654"
    path = tmp_path / "journal-secret-name.db"
    log = EventLog.open(path)
    event = make_event(summary=marker)
    log.put(event)
    rendered: list[str] = []

    with pytest.raises(EventConflictError) as conflict:
        log.put(make_event(summary=marker + "!"))
    rendered.append("".join(traceback.format_exception(conflict.value)))

    with pytest.raises(ValidationError) as invalid:
        log.put(make_event(summary=marker, duration_s=-5, duration_basis="measured"))
    rendered.append("".join(traceback.format_exception(invalid.value)))

    with pytest.raises(NotFoundError) as missing:
        log.get(Key(source="manual", source_event_id="absent"))
    rendered.append("".join(traceback.format_exception(missing.value)))

    with pytest.raises(RevisionConflictError) as stale:
        log.set_category(Key(source="manual", source_event_id="m1"), "review", expected_revision=7)
    rendered.append("".join(traceback.format_exception(stale.value)))

    log.close()
    for text in rendered:
        assert marker not in text
        assert "journal-secret-name" not in text
        assert "sqlite3" not in text
    assert [str(error) for error in (conflict.value, invalid.value, missing.value)] == [
        "event_conflict",
        "invalid_input",
        "event_not_found",
    ]


def test_operations_write_no_observable_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "journal-secret-name.db"
    log = EventLog.open(path)
    log.put(make_event(summary="СЕКРЕТНОЕ-ЗНАЧЕНИЕ"))
    log.set_category(Key(source="manual", source_event_id="m1"), "review", expected_revision=0)
    log.get(Key(source="manual", source_event_id="m1"))
    log.close()
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""
    assert caplog.records == []
