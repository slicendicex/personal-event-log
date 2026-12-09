"""Pure, storage-free event type classification (§5.1).

The result depends only on the event type and the fixed v1 rule table.
"""

from __future__ import annotations

from dataclasses import dataclass

from .errors import ValidationError
from .types import Category
from .validation import slug_is_valid

# (event types, category, rule id) — every rule of table v1.
_RULES: tuple[tuple[frozenset[str], Category, str], ...] = (
    (frozenset({"editor.active", "git.commit"}), "development", "v1.development"),
    (frozenset({"github.review"}), "review", "v1.review"),
    (frozenset({"agent.run"}), "automation", "v1.automation"),
)
_FALLBACK_CATEGORY: Category = "other"
_FALLBACK_RULE_ID = "v1.other"


@dataclass(frozen=True)
class AutoCategory:
    """Rule result for one event type, carrying its versioned rule id."""

    category: Category
    rule_id: str


def classify(event_type: str) -> AutoCategory:
    """Return the automatic category of a valid Slug event type."""

    if not slug_is_valid(event_type):
        raise ValidationError() from None
    for event_types, category, rule_id in _RULES:
        if event_type in event_types:
            return AutoCategory(category, rule_id)
    return AutoCategory(_FALLBACK_CATEGORY, _FALLBACK_RULE_ID)


__all__ = ["AutoCategory", "classify"]
