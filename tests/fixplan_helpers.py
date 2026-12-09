"""Shared helpers for the fix-plan regression tests."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from personal_event_log import Event, EventLog, SchemaError

APPLICATION_ID = 0x50454C31
USER_VERSION = 1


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


def markers(path: Path) -> tuple[int, int]:
    connection = sqlite3.connect(str(path))
    try:
        return (
            int(connection.execute("PRAGMA application_id").fetchone()[0]),
            int(connection.execute("PRAGMA user_version").fetchone()[0]),
        )
    finally:
        connection.close()


def make_reference(path: Path) -> None:
    """Create a reference v1 journal at *path* and close it."""

    EventLog.open(path).close()


def schema_objects(path: Path) -> list[tuple[str, str, str]]:
    connection = sqlite3.connect(str(path))
    try:
        return connection.execute(
            "SELECT type, name, sql FROM sqlite_master"
            " WHERE sql IS NOT NULL"
            " ORDER BY CASE type WHEN 'table' THEN 0 WHEN 'index' THEN 1 ELSE 2 END, name"
        ).fetchall()
    finally:
        connection.close()


def rebuild(
    path: Path,
    overrides: dict[str, str],
    extra: tuple[str, ...] = (),
) -> None:
    """Recreate *path* from its own DDL with named objects replaced."""

    objects = schema_objects(path)
    path.unlink()
    connection = sqlite3.connect(str(path))
    try:
        for _kind, name, sql in objects:
            connection.execute(overrides.get(name, sql))
        for statement in extra:
            connection.execute(statement)
        connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
        connection.execute(f"PRAGMA user_version = {USER_VERSION}")
        connection.commit()
    finally:
        connection.close()


def object_sql(path: Path, name: str) -> str:
    for _kind, object_name, sql in schema_objects(path):
        if object_name == name:
            return sql
    raise AssertionError(f"missing object {name}")


def assert_schema_rejected(path: Path) -> None:
    before = path.read_bytes()
    with pytest.raises(SchemaError) as excinfo:
        EventLog.open(path)
    assert str(excinfo.value) == "unsupported_schema"
    assert path.read_bytes() == before
