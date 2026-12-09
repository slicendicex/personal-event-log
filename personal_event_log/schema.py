"""Schema v1 of the Personal Event Log store (§2, §3).

The format markers are ``application_id = 0x50454C31`` and ``user_version = 1``.
Initialization happens in one transaction; an unsupported file is never reset.
"""

from __future__ import annotations

import sqlite3

from .errors import SchemaError

APPLICATION_ID = 0x50454C31
USER_VERSION = 1
_EVENT_KEY = ("source", "source_event_id")

# (name, declared type, NOT NULL, position inside the primary key)
EVENT_COLUMNS: tuple[tuple[str, str, bool, int], ...] = (
    ("source", "TEXT", True, 1),
    ("source_event_id", "TEXT", True, 2),
    ("started_at_s", "INTEGER", True, 0),
    ("timezone", "TEXT", True, 0),
    ("actor", "TEXT", True, 0),
    ("event_type", "TEXT", True, 0),
    ("project", "TEXT", False, 0),
    ("summary", "TEXT", True, 0),
    ("source_ref", "TEXT", True, 0),
    ("duration_s", "INTEGER", False, 0),
    ("duration_basis", "TEXT", False, 0),
    ("run_id", "TEXT", False, 0),
)

REVISION_COLUMNS: tuple[tuple[str, str, bool, int], ...] = (
    ("source", "TEXT", True, 1),
    ("source_event_id", "TEXT", True, 2),
    ("revision", "INTEGER", True, 3),
    ("category", "TEXT", False, 0),
)

_EVENTS_TABLE_SQL = """
CREATE TABLE events (
    source TEXT NOT NULL COLLATE BINARY,
    source_event_id TEXT NOT NULL COLLATE BINARY,
    started_at_s INTEGER NOT NULL,
    timezone TEXT NOT NULL,
    actor TEXT NOT NULL,
    event_type TEXT NOT NULL,
    project TEXT,
    summary TEXT NOT NULL,
    source_ref TEXT NOT NULL,
    duration_s INTEGER,
    duration_basis TEXT,
    run_id TEXT,
    PRIMARY KEY (source, source_event_id)
)
""".strip()

_EVENTS_INDEX_SQL = "CREATE INDEX events_started_at_s ON events (started_at_s)"

_REVISIONS_TABLE_SQL = """
CREATE TABLE category_revisions (
    source TEXT NOT NULL COLLATE BINARY,
    source_event_id TEXT NOT NULL COLLATE BINARY,
    revision INTEGER NOT NULL,
    category TEXT,
    PRIMARY KEY (source, source_event_id, revision),
    FOREIGN KEY (source, source_event_id)
        REFERENCES events (source, source_event_id)
)
""".strip()

SCHEMA_STATEMENTS = (_EVENTS_TABLE_SQL, _EVENTS_INDEX_SQL, _REVISIONS_TABLE_SQL)


def read_markers(connection: sqlite3.Connection) -> tuple[int, int]:
    """Return ``(application_id, user_version)`` of the opened file."""

    application_id = int(connection.execute("PRAGMA application_id").fetchone()[0])
    user_version = int(connection.execute("PRAGMA user_version").fetchone()[0])
    return application_id, user_version


def has_application_objects(connection: sqlite3.Connection) -> bool:
    """Return ``True`` when the file holds any non-internal SQLite object."""

    row = connection.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE name NOT LIKE 'sqlite\\_%' ESCAPE '\\'"
    ).fetchone()
    return int(row[0]) > 0


def initialize(connection: sqlite3.Connection) -> None:
    """Create schema v1 or accept a peer's v1, under the initialization lock.

    The state is re-read after ``BEGIN IMMEDIATE``: a peer may have completed
    initialization between the caller's snapshot and this lock. Only an empty
    file with zero markers is initialized; any other state is rejected.
    """

    connection.execute("BEGIN IMMEDIATE")
    try:
        markers = read_markers(connection)
        if markers == (APPLICATION_ID, USER_VERSION):
            verify_schema(connection)
            connection.execute("COMMIT")
            return
        if markers != (0, 0) or has_application_objects(connection):
            raise SchemaError()
        for statement in SCHEMA_STATEMENTS:
            connection.execute(statement)
        connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
        connection.execute(f"PRAGMA user_version = {USER_VERSION}")
        connection.execute("COMMIT")
    except BaseException:
        _rollback(connection)
        raise


def verify_schema(connection: sqlite3.Connection) -> None:
    """Reject a file whose marker-claimed v1 structure is incompatible."""

    if not _has_table(connection, "events"):
        raise SchemaError()
    if not _has_table(connection, "category_revisions"):
        raise SchemaError()
    _verify_columns(connection, "events", EVENT_COLUMNS)
    _verify_columns(connection, "category_revisions", REVISION_COLUMNS)
    _verify_binary_key_collation(connection, "events")
    _verify_binary_key_collation(connection, "category_revisions")
    if not _has_started_at_index(connection):
        raise SchemaError()
    if not _has_revision_foreign_key(connection):
        raise SchemaError()


def _has_table(connection: sqlite3.Connection, name: str) -> bool:
    row = connection.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    ).fetchone()
    return int(row[0]) > 0


def _pragma_rows(
    connection: sqlite3.Connection, pragma: str, name: str
) -> list[tuple]:
    # Direct PRAGMAs cannot be shadowed by a table named pragma_*. The object
    # name goes in a quoted SQL literal because this syntax has no bind parameters.
    argument = "'" + name.replace("'", "''") + "'"
    return connection.execute(f"PRAGMA main.{pragma}({argument})").fetchall()


def _verify_columns(
    connection: sqlite3.Connection,
    table: str,
    expected: tuple[tuple[str, str, bool, int], ...],
) -> None:
    """Compare column metadata by name and check the primary-key order."""

    rows = _pragma_rows(connection, "table_info", table)
    actual = {
        name: (column_type.upper(), bool(notnull))
        for _cid, name, column_type, notnull, _default, _position in rows
    }
    expected_columns = {
        name: (column_type, notnull) for name, column_type, notnull, _position in expected
    }
    if actual != expected_columns:
        raise SchemaError()

    actual_key = [
        name
        for _, name, _, _, _, position in sorted(rows, key=lambda row: row[5])
        if position > 0
    ]
    expected_key = [
        name
        for name, _type, _notnull, position in sorted(expected, key=lambda column: column[3])
        if position > 0
    ]
    if actual_key != expected_key:
        raise SchemaError()


def _primary_key_index(connection: sqlite3.Connection, table: str) -> str | None:
    rows = _pragma_rows(connection, "index_list", table)
    for _seq, name, _unique, origin, _partial in rows:
        if origin == "pk":
            return name
    return None


def _index_key_columns(
    connection: sqlite3.Connection, index_name: str
) -> tuple[tuple[str | None, str], ...]:
    rows = _pragma_rows(connection, "index_xinfo", index_name)
    return tuple(
        (name, collation.upper())
        for _seq, _cid, name, _desc, collation, is_key in sorted(rows)
        if is_key
    )


def _verify_binary_key_collation(
    connection: sqlite3.Connection, table: str
) -> None:
    """Check binary comparison in the primary key and in column predicates."""

    index_name = _primary_key_index(connection, table)
    if index_name is None:
        raise SchemaError()
    columns = _index_key_columns(connection, index_name)
    if len(columns) < 2:
        raise SchemaError()
    if any(collation != "BINARY" for _name, collation in columns):
        raise SchemaError()

    for column in _EVENT_KEY:
        # UNION inherits the column's collation even though its first SELECT
        # returns no rows. NOCASE folds 'a' with 'A'; RTRIM folds 'a' with 'a '.
        count = connection.execute(
            f"SELECT COUNT(*) FROM (SELECT {column} FROM main.{table} WHERE 0"
            " UNION SELECT ? UNION SELECT ? UNION SELECT ?)",
            ("a", "A", "a "),
        ).fetchone()[0]
        if count != 3:
            raise SchemaError()


def _has_started_at_index(connection: sqlite3.Connection) -> bool:
    found = False
    identity = {(column, "BINARY") for column in _EVENT_KEY}
    indexes = _pragma_rows(connection, "index_list", "events")
    for _seq, name, unique, _origin, _partial in indexes:
        columns = _index_key_columns(connection, name)
        if unique:
            # An extra UNIQUE index must include the binary identity so that
            # neither its columns nor its expressions can constrain distinct facts.
            if not identity.issubset(columns):
                raise SchemaError()
        elif [column for column, _collation in columns] == ["started_at_s"]:
            found = True
    return found


def _has_revision_foreign_key(connection: sqlite3.Connection) -> bool:
    rows = _pragma_rows(connection, "foreign_key_list", "category_revisions")
    if len(rows) != 2:
        return False
    first, second = sorted(rows, key=lambda row: row[1])
    if first[0] != second[0] or first[2] != "events" or second[2] != "events":
        return False
    if first[4] is None and second[4] is None:
        # REFERENCES events without a target list follows the parent PK order.
        return (first[3], second[3]) == _EVENT_KEY
    return {(first[3], first[4]), (second[3], second[4])} == {
        (column, column) for column in _EVENT_KEY
    }


def _rollback(connection: sqlite3.Connection) -> None:
    try:
        connection.execute("ROLLBACK")
    except sqlite3.Error:
        pass


__all__ = [
    "APPLICATION_ID",
    "USER_VERSION",
    "EVENT_COLUMNS",
    "REVISION_COLUMNS",
    "SCHEMA_STATEMENTS",
    "read_markers",
    "has_application_objects",
    "initialize",
    "verify_schema",
]
