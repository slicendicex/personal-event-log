"""Immutable public record types of the Personal Event Log contract (§4)."""

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from .types import Actor, Basis, Category

if TYPE_CHECKING:
    from .classification import AutoCategory


@dataclass(frozen=True, kw_only=True)
class Key:
    """Stable identity of a fact inside its source namespace."""

    source: str
    source_event_id: str


@dataclass(frozen=True, kw_only=True)
class Event:
    """One normalized observation delivered by trusted local caller code.

    All fields are passed by name; ``None``-allowed fields default to ``None``.
    Domain checks run in :func:`personal_event_log.validate_event`.
    """

    source: str
    source_event_id: str
    started_at_s: int
    timezone: str
    actor: Actor
    event_type: str
    project: str | None = None
    summary: str
    source_ref: str
    duration_s: int | None = None
    duration_basis: Basis | None = None
    run_id: str | None = None


@dataclass(frozen=True)
class Revision:
    """One manual category decision; ``None`` removes an earlier correction."""

    revision: int
    category: Category | None


@dataclass(frozen=True)
class EventView:
    """Full card of one fact: observation, rule result and manual history."""

    fact: Event
    auto: "AutoCategory"
    revisions: tuple[Revision, ...]
    effective_category: Category


@dataclass(frozen=True)
class Span:
    """Half-open UTC second interval ``[start_s, end_s)`` inside the day."""

    start_s: int
    end_s: int


@dataclass(frozen=True)
class Evidence:
    """One included fact with the values needed to reproduce its totals."""

    key: Key
    actor: Actor
    project: str | None
    run_id: str | None
    source_ref: str
    category: Category
    category_revision: int
    duration_s: int | None
    duration_basis: Basis | None
    spans: tuple[Span, ...]


@dataclass(frozen=True)
class ActorTotal:
    """Totals of one actor group inside the requested day."""

    event_count: int
    unknown_duration_count: int
    covered_s: int


@dataclass(frozen=True)
class DailySummary:
    """Verified summary of one local calendar day."""

    day: date
    timezone: str
    user: ActorTotal
    agent: ActorTotal
    unknown: ActorTotal
    evidence: tuple[Evidence, ...]


__all__ = [
    "Key",
    "Event",
    "Revision",
    "EventView",
    "Span",
    "Evidence",
    "ActorTotal",
    "DailySummary",
]
