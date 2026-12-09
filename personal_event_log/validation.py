"""Domain validation of one input fact (§3.1, §6).

Only the fixed field set of the contract is accepted. Validation raises
``ValidationError`` whose rendered text is the machine code ``invalid_input``;
no input value is ever echoed.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone as _timezone

from .errors import ValidationError
from .models import Event
from .timezones import is_supported_zone

# ``[a-z][a-z0-9_.-]{0,63}`` — slug of a source, event type or project alias.
_SLUG = re.compile(r"[a-z][a-z0-9_.-]{0,63}")
# ``[A-Za-z0-9][A-Za-z0-9_.-]{0,127}`` — source event id, reference token, run id.
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
# Second allowed reference form, only for ``source == "github"``.
_GITHUB_REF = re.compile(
    r"https://github\.com"
    r"/(?P<owner>[A-Za-z0-9_-]{1,64})"
    r"/(?P<repository>[A-Za-z0-9_.-]{1,100})"
    r"/(?:issues|pull)/[1-9][0-9]{0,17}"
)

# POSIX seconds: 2000-01-01T00:00:00Z inclusive, 2100-01-01T00:00:00Z exclusive.
_START_MIN = int(datetime(2000, 1, 1, tzinfo=_timezone.utc).timestamp())
_END_MAX = int(datetime(2100, 1, 1, tzinfo=_timezone.utc).timestamp())

_ACTORS = frozenset({"user", "agent", "unknown"})
_BASES = frozenset({"measured", "declared"})
_SRC_SCHEME = "src://"
_GITHUB_SOURCE = "github"
_MANUAL_SOURCE = "manual"
_SUMMARY_MAX = 160
_DOT_COMPONENTS = frozenset({".", ".."})


def _is_int(value: object) -> bool:
    """Integer without the ``bool`` subtype."""

    return isinstance(value, int) and not isinstance(value, bool)


def slug_is_valid(value: object) -> bool:
    """Return ``True`` when *value* matches the Slug format."""

    return isinstance(value, str) and _SLUG.fullmatch(value) is not None


def token_is_valid(value: object) -> bool:
    """Return ``True`` when *value* matches the Token format."""

    return isinstance(value, str) and _TOKEN.fullmatch(value) is not None


def _is_valid_summary(value: object) -> bool:
    if not isinstance(value, str):
        return False
    if not 1 <= len(value) <= _SUMMARY_MAX:
        return False
    if not all(character.isprintable() for character in value):
        return False
    return not value[0].isspace() and not value[-1].isspace()


def _is_valid_source_ref(event: Event) -> bool:
    reference = event.source_ref
    if not isinstance(reference, str):
        return False
    if reference.startswith(_SRC_SCHEME):
        source, separator, token = reference[len(_SRC_SCHEME) :].partition("/")
        if not separator or "/" in token:
            return False
        if source != event.source or not token_is_valid(token):
            return False
        if event.source == _MANUAL_SOURCE and token != event.source_event_id:
            return False
        return True
    if event.source != _GITHUB_SOURCE:
        return False
    match = _GITHUB_REF.fullmatch(reference)
    if match is None:
        return False
    return (
        match.group("owner") not in _DOT_COMPONENTS
        and match.group("repository") not in _DOT_COMPONENTS
    )


def validate_event(event: Event) -> None:
    """Validate every field and field relationship of *event*.

    Returns ``None`` for a valid fact and raises ``ValidationError`` otherwise.
    """

    if not isinstance(event, Event):
        raise ValidationError()
    if not slug_is_valid(event.source):
        raise ValidationError()
    if not token_is_valid(event.source_event_id):
        raise ValidationError()
    if not _is_int(event.started_at_s):
        raise ValidationError()
    if not _START_MIN <= event.started_at_s < _END_MAX:
        raise ValidationError()
    if not is_supported_zone(event.timezone):
        raise ValidationError()
    if not isinstance(event.actor, str) or event.actor not in _ACTORS:
        raise ValidationError()
    if not slug_is_valid(event.event_type):
        raise ValidationError()
    if event.project is not None and not slug_is_valid(event.project):
        raise ValidationError()
    if not _is_valid_summary(event.summary):
        raise ValidationError()
    if not _is_valid_source_ref(event):
        raise ValidationError()

    duration = event.duration_s
    basis = event.duration_basis
    if duration is None:
        if basis is not None:
            raise ValidationError()
    elif basis is None:
        raise ValidationError()
    else:
        if not _is_int(duration) or duration < 0:
            raise ValidationError()
        if not isinstance(basis, str) or basis not in _BASES:
            raise ValidationError()
        if event.started_at_s + duration > _END_MAX:
            raise ValidationError()

    if event.run_id is not None:
        if event.actor != "agent" or not token_is_valid(event.run_id):
            raise ValidationError()


__all__ = ["validate_event"]
