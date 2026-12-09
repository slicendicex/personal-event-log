"""B-10 regressions: Key fields are passed by name like Event fields."""

from __future__ import annotations

import dataclasses
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from personal_event_log import EventLog, Key, ValidationError

from fixplan_helpers import make_event

START = int(datetime(2026, 12, 8, 12, tzinfo=timezone.utc).timestamp())


def test_positional_key_construction_is_rejected() -> None:
    with pytest.raises(TypeError):
        Key("manual", "m1")  # type: ignore[misc]


def test_named_key_construction_equality_and_immutability() -> None:
    key = Key(source="manual", source_event_id="m1")
    assert key == Key(source="manual", source_event_id="m1")
    assert key != Key(source="manual", source_event_id="m2")
    assert key != Key(source="other", source_event_id="m1")
    with pytest.raises(dataclasses.FrozenInstanceError):
        key.source = "other"  # type: ignore[misc]


def test_key_values_are_validated_by_the_store(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    key = Key(source="bad source", source_event_id="m1")
    with pytest.raises(ValidationError) as excinfo:
        log.get(key)
    assert str(excinfo.value) == "invalid_input"
    with pytest.raises(ValidationError):
        log.set_category(key, "review", expected_revision=0)
    log.close()


def test_summary_builds_named_keys_for_evidence(tmp_path: Path) -> None:
    log = EventLog.open(tmp_path / "log.db")
    assert log.put(make_event(started_at_s=START, timezone="UTC")) == "inserted"
    summary = log.daily_summary(date(2026, 12, 8), "UTC")
    assert summary.evidence[0].key == Key(
        source="manual", source_event_id="m1"
    )
    log.close()
