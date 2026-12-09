"""Personal Event Log — public facade of the MVP contract (§4)."""

from .classification import AutoCategory, classify
from .errors import (
    BusyError,
    ClosedError,
    EventConflictError,
    EventLogError,
    NotFoundError,
    RevisionConflictError,
    SchemaError,
    StorageError,
    ValidationError,
)
from .models import (
    ActorTotal,
    DailySummary,
    Event,
    EventView,
    Evidence,
    Key,
    Revision,
    Span,
)
from .storage import EventLog
from .types import Actor, Basis, Category
from .validation import validate_event

__all__ = [
    "Actor",
    "Basis",
    "Category",
    "Key",
    "Event",
    "EventLog",
    "Revision",
    "EventView",
    "Span",
    "Evidence",
    "ActorTotal",
    "DailySummary",
    "AutoCategory",
    "classify",
    "validate_event",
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
