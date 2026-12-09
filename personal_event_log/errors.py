"""Public exception hierarchy of the Personal Event Log contract (§6).

Each handled exception renders exactly its machine code via ``str(error)``.
Original values and driver text are never part of the rendered chain.
"""


class EventLogError(Exception):
    """Base class for every error raised by the package."""

    code = "event_log_error"

    def __init__(self) -> None:
        super().__init__(self.code)

    def __str__(self) -> str:
        return self.code


class ValidationError(EventLogError):
    """Type, format, range or field-relationship violation."""

    code = "invalid_input"


class NotFoundError(EventLogError):
    """A valid key is absent from the journal."""

    code = "event_not_found"


class EventConflictError(EventLogError):
    """The stored fact under the same key differs from the input fact."""

    code = "event_conflict"


class RevisionConflictError(EventLogError):
    """The current revision differs from the expected one."""

    code = "revision_conflict"


class ClosedError(EventLogError):
    """The instance has already been closed."""

    code = "closed"


class SchemaError(EventLogError):
    """The opened file carries foreign, unsupported or incompatible markers."""

    code = "unsupported_schema"


class BusyError(EventLogError):
    """The SQLite write lock outlived the configured wait."""

    code = "store_busy"


class StorageError(EventLogError):
    """Filesystem, corruption or other SQLite failure."""

    code = "storage_error"


__all__ = [
    "EventLogError",
    "ValidationError",
    "NotFoundError",
    "EventConflictError",
    "RevisionConflictError",
    "ClosedError",
    "SchemaError",
    "BusyError",
    "StorageError",
]
