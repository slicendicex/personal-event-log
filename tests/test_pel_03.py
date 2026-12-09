"""Developer tests for PEL-03: pure classification with a versioned rule id."""

from __future__ import annotations

import dataclasses
from typing import get_args

import pytest

from personal_event_log import (
    AutoCategory,
    Category,
    Event,
    ValidationError,
    classify,
    validate_event,
)


def test_category_literal_values() -> None:
    assert set(get_args(Category)) == {"development", "review", "automation", "other"}


def test_autocategory_structure() -> None:
    names = [field.name for field in dataclasses.fields(AutoCategory)]
    assert names == ["category", "rule_id"]
    result = AutoCategory(category="review", rule_id="v1.review")
    assert result.category == "review"
    assert result.rule_id == "v1.review"


def test_autocategory_equality_and_immutability() -> None:
    assert AutoCategory("review", "v1.review") == AutoCategory("review", "v1.review")
    assert AutoCategory("review", "v1.review") != AutoCategory("review", "v1.development")
    result = AutoCategory("review", "v1.review")
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.category = "other"  # type: ignore[misc]
    assert result.category == "review"


@pytest.mark.parametrize(
    ("event_type", "expected"),
    [
        ("editor.active", ("development", "v1.development")),
        ("git.commit", ("development", "v1.development")),
        ("github.review", ("review", "v1.review")),
        ("agent.run", ("automation", "v1.automation")),
        ("manual.note", ("other", "v1.other")),
        ("agent.run.extra", ("other", "v1.other")),
        ("a", ("other", "v1.other")),
        ("a" + "b" * 63, ("other", "v1.other")),
    ],
)
def test_classification(event_type: str, expected: tuple[str, str]) -> None:
    result = classify(event_type)
    assert isinstance(result, AutoCategory)
    assert (result.category, result.rule_id) == expected


@pytest.mark.parametrize(
    "event_type",
    ["Agent.Run", "Editor.Active", "", "-lead", "a/b", "событие", "a" * 65, None, 7],
)
def test_classify_rejects_invalid_slug(event_type: object) -> None:
    with pytest.raises(ValidationError) as excinfo:
        classify(event_type)  # type: ignore[arg-type]
    assert str(excinfo.value) == "invalid_input"


def test_classify_is_deterministic() -> None:
    assert classify("github.review") == classify("github.review")


def test_validation_still_rejects_negative_duration() -> None:
    event = Event(
        source="manual",
        source_event_id="m1",
        started_at_s=1_765_152_000,
        timezone="Europe/Moscow",
        actor="user",
        event_type="manual.note",
        summary="Описание",
        source_ref="src://manual/m1",
        duration_s=-1,
        duration_basis="measured",
    )
    with pytest.raises(ValidationError) as excinfo:
        validate_event(event)
    assert str(excinfo.value) == "invalid_input"
