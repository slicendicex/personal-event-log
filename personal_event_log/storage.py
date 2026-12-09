"""SQLite lifecycle, atomic insertion and conflict detection (§2, §4, §5.3)."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path
from typing import Literal

from .classification import classify
from .errors import (
    BusyError,
    ClosedError,
    EventConflictError,
    NotFoundError,
    RevisionConflictError,
    SchemaError,
    StorageError,
    ValidationError,
)
from .models import DailySummary, Event, EventView, Key, Revision
from .summary import summarize, validate_request
from .timezones import utc_day_intervals
from .types import Category
from .schema import (
    APPLICATION_ID,
    USER_VERSION,
    has_application_objects,
    initialize,
    read_markers,
    verify_schema,
)
from .validation import slug_is_valid, token_is_valid, validate_event

_BUSY_TIMEOUT_S = 5.0
_MEMORY_NAME = ":memory:"
_URI_PREFIX = "file:"

_SELECT_SQL = (
    "SELECT source, source_event_id, started_at_s, timezone, actor, event_type,"
    " project, summary, source_ref, duration_s, duration_basis, run_id"
    " FROM events WHERE source = ? AND source_event_id = ?"
)

_INSERT_SQL = (
    "INSERT INTO events (source, source_event_id, started_at_s, timezone, actor,"
    " event_type, project, summary, source_ref, duration_s, duration_basis, run_id)"
    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)

_FACT_EXISTS_SQL = "SELECT 1 FROM events WHERE source = ? AND source_event_id = ?"

_SELECT_REVISIONS_SQL = (
    "SELECT revision, category FROM category_revisions"
    " WHERE source = ? AND source_event_id = ? ORDER BY revision ASC"
)

_CURRENT_REVISION_SQL = (
    "SELECT MAX(revision) FROM category_revisions"
    " WHERE source = ? AND source_event_id = ?"
)

_INSERT_REVISION_SQL = (
    "INSERT INTO category_revisions (source, source_event_id, revision, category)"
    " VALUES (?, ?, ?, ?)"
)

_CATEGORIES = frozenset({"development", "review", "automation", "other"})

_SUMMARY_SQL = """
SELECT e.source, e.source_event_id, e.started_at_s, e.timezone, e.actor,
       e.event_type, e.project, e.summary, e.source_ref, e.duration_s,
       e.duration_basis, e.run_id, latest.revision, latest.category
FROM events AS e
LEFT JOIN category_revisions AS latest
       ON latest.source = e.source
      AND latest.source_event_id = e.source_event_id
      AND latest.revision = (
            SELECT MAX(revision) FROM category_revisions AS inner_latest
             WHERE inner_latest.source = e.source
               AND inner_latest.source_event_id = e.source_event_id
      )
WHERE (e.duration_s IS NOT NULL AND e.duration_s > 0
       AND e.started_at_s < ? AND e.started_at_s + e.duration_s > ?)
   OR (e.duration_s IS NULL
       AND e.started_at_s >= ? AND e.started_at_s < ?)
   OR (e.duration_s = 0
       AND e.started_at_s >= ? AND e.started_at_s < ?)
"""


class EventLog:
    """One SQLite-backed journal instance serving one thread."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection: sqlite3.Connection | None = connection

    @classmethod
    def open(cls, path: Path) -> "EventLog":
        """Open or initialize the journal at *path*."""

        if not isinstance(path, Path):
            raise ValidationError() from None
        raw = str(path)
        if raw == _MEMORY_NAME:
            raise ValidationError() from None
        if raw[: len(_URI_PREFIX)].lower() == _URI_PREFIX:
            raise ValidationError() from None
        try:
            connection = sqlite3.connect(
                raw, timeout=_BUSY_TIMEOUT_S, isolation_level=None
            )
        except ValueError:
            raise ValidationError() from None
        except (sqlite3.Error, OSError):
            raise StorageError() from None
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute(f"PRAGMA busy_timeout = {int(_BUSY_TIMEOUT_S * 1000)}")
            markers, objects = _read_snapshot(connection)
            if markers == (APPLICATION_ID, USER_VERSION):
                verify_schema(connection)
            elif markers == (0, 0) and not objects:
                initialize(connection)
            else:
                raise SchemaError()
        except (ValidationError, SchemaError):
            connection.close()
            raise
        except sqlite3.Error as exc:
            error = _error_for(exc)
            connection.close()
            raise error from None
        except BaseException:
            connection.close()
            raise
        return cls(connection)

    def put(self, event: Event) -> Literal["inserted", "duplicate"]:
        """Insert *event* once, or confirm an identical fact is already stored."""

        connection = self._live_connection()
        validate_event(event)
        values = (
            event.source,
            event.source_event_id,
            event.started_at_s,
            event.timezone,
            event.actor,
            event.event_type,
            event.project,
            event.summary,
            event.source_ref,
            event.duration_s,
            event.duration_basis,
            event.run_id,
        )
        try:
            connection.execute("BEGIN IMMEDIATE")
        except sqlite3.Error as exc:
            raise _error_for(exc) from None
        try:
            row = connection.execute(
                _SELECT_SQL, (event.source, event.source_event_id)
            ).fetchone()
            if row is None:
                connection.execute(_INSERT_SQL, values)
                connection.execute("COMMIT")
                return "inserted"
            connection.execute("ROLLBACK")
            if tuple(row) == values:
                return "duplicate"
        except sqlite3.Error as exc:
            raise _error_for(exc) from None
        except Exception:
            raise StorageError() from None
        finally:
            if connection.in_transaction:
                _rollback(connection)
        raise EventConflictError()

    def get(self, key: Key) -> EventView:
        """Return the fact card for *key* with its full revision history."""

        connection = self._live_connection()
        _validate_key(key)
        try:
            connection.execute("BEGIN")
            row = connection.execute(_SELECT_SQL, (key.source, key.source_event_id)).fetchone()
            if row is None:
                connection.execute("ROLLBACK")
                raise NotFoundError()
            history = tuple(
                Revision(int(number), category)
                for number, category in connection.execute(
                    _SELECT_REVISIONS_SQL, (key.source, key.source_event_id)
                ).fetchall()
            )
            connection.execute("COMMIT")
        except (NotFoundError, ValidationError):
            raise
        except sqlite3.Error as exc:
            _rollback(connection)
            raise _error_for(exc) from None
        fact = _event_from_row(row)
        auto = classify(fact.event_type)
        if history and history[-1].category is not None:
            effective = history[-1].category
        else:
            effective = auto.category
        return EventView(
            fact=fact, auto=auto, revisions=history, effective_category=effective
        )

    def set_category(
        self,
        key: Key,
        category: Category | None,
        *,
        expected_revision: int,
    ) -> Revision:
        """Append one manual revision when *expected_revision* is current."""

        connection = self._live_connection()
        _validate_key(key)
        if category is not None and (
            not isinstance(category, str) or category not in _CATEGORIES
        ):
            raise ValidationError() from None
        if (
            isinstance(expected_revision, bool)
            or not isinstance(expected_revision, int)
            or expected_revision < 0
        ):
            raise ValidationError() from None
        try:
            connection.execute("BEGIN IMMEDIATE")
        except sqlite3.Error as exc:
            raise _error_for(exc) from None
        try:
            exists = connection.execute(
                _FACT_EXISTS_SQL, (key.source, key.source_event_id)
            ).fetchone()
            if exists is not None:
                current = connection.execute(
                    _CURRENT_REVISION_SQL, (key.source, key.source_event_id)
                ).fetchone()[0]
                current_revision = 0 if current is None else int(current)
                if current_revision == expected_revision:
                    revision = current_revision + 1
                    connection.execute(
                        _INSERT_REVISION_SQL,
                        (key.source, key.source_event_id, revision, category),
                    )
                    connection.execute("COMMIT")
                    return Revision(revision, category)
            connection.execute("ROLLBACK")
        except sqlite3.Error as exc:
            raise _error_for(exc) from None
        except Exception:
            raise StorageError() from None
        finally:
            if connection.in_transaction:
                _rollback(connection)
        if exists is None:
            raise NotFoundError()
        raise RevisionConflictError()

    def daily_summary(self, day: date, timezone: str) -> DailySummary:
        """Summarize one explicit local calendar day in one snapshot."""

        connection = self._live_connection()
        validate_request(day, timezone)
        intervals = utc_day_intervals(day, timezone)
        if not intervals:
            return summarize(day, timezone, ())
        window_start = intervals[0][0]
        window_end = intervals[-1][1]
        try:
            connection.execute("BEGIN")
            rows = connection.execute(
                _SUMMARY_SQL,
                (
                    window_end,
                    window_start,
                    window_start,
                    window_end,
                    window_start,
                    window_end,
                ),
            ).fetchall()
            connection.execute("COMMIT")
        except sqlite3.Error as exc:
            _rollback(connection)
            raise _error_for(exc) from None
        records = [
            (
                _event_from_row(row),
                0 if row[12] is None else int(row[12]),
                row[13],
            )
            for row in rows
        ]
        return summarize(day, timezone, records)

    def close(self) -> None:
        """Release the connection; repeated calls are allowed."""

        connection = self._connection
        if connection is None:
            return
        self._connection = None
        try:
            connection.close()
        except sqlite3.Error as exc:
            raise _error_for(exc) from None

    def _live_connection(self) -> sqlite3.Connection:
        if self._connection is None:
            raise ClosedError() from None
        return self._connection


def _read_snapshot(connection: sqlite3.Connection) -> tuple[tuple[int, int], bool]:
    """Read markers and application-object presence from one snapshot.

    A concurrent initialization is either fully visible or not visible at all,
    so the open decision never mixes a pre-init marker with a post-init schema.
    """

    connection.execute("BEGIN")
    try:
        markers = read_markers(connection)
        objects = has_application_objects(connection)
        connection.execute("COMMIT")
    except BaseException:
        _rollback(connection)
        raise
    return markers, objects


def _validate_key(key: object) -> None:
    if not isinstance(key, Key):
        raise ValidationError() from None
    if not slug_is_valid(key.source) or not token_is_valid(key.source_event_id):
        raise ValidationError() from None


def _event_from_row(row: tuple) -> Event:
    return Event(
        source=row[0],
        source_event_id=row[1],
        started_at_s=row[2],
        timezone=row[3],
        actor=row[4],
        event_type=row[5],
        project=row[6],
        summary=row[7],
        source_ref=row[8],
        duration_s=row[9],
        duration_basis=row[10],
        run_id=row[11],
    )


def _error_for(exc: sqlite3.Error) -> Exception:
    code = getattr(exc, "sqlite_errorcode", None)
    if isinstance(code, int) and code & 0xFF in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        return BusyError()
    return StorageError()


def _rollback(connection: sqlite3.Connection) -> None:
    try:
        connection.execute("ROLLBACK")
    except sqlite3.Error:
        pass


__all__ = ["EventLog"]
