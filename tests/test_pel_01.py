"""Developer tests for PEL-01: input types, validation and safe references."""

from __future__ import annotations

import dataclasses
from datetime import datetime, timezone
from typing import get_args

import pytest

import personal_event_log
from personal_event_log import (
    Actor,
    Basis,
    Event,
    EventLogError,
    Key,
    ValidationError,
    validate_event,
)

START_MIN = int(datetime(2000, 1, 1, tzinfo=timezone.utc).timestamp())
END_MAX = int(datetime(2100, 1, 1, tzinfo=timezone.utc).timestamp())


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


def assert_invalid(event: object) -> None:
    with pytest.raises(ValidationError) as excinfo:
        validate_event(event)  # type: ignore[arg-type]
    assert str(excinfo.value) == "invalid_input"


# --- Key -------------------------------------------------------------------


def test_key_public_fields() -> None:
    names = [field.name for field in dataclasses.fields(Key)]
    assert names == ["source", "source_event_id"]
    key = Key(source="manual", source_event_id="m1")
    assert (key.source, key.source_event_id) == ("manual", "m1")


def test_key_equality_by_value() -> None:
    assert Key(source="manual", source_event_id="m1") == Key(source="manual", source_event_id="m1")
    assert Key(source="manual", source_event_id="m1") != Key(source="manual", source_event_id="m2")
    assert Key(source="manual", source_event_id="m1") != Key(source="other", source_event_id="m1")


def test_key_is_immutable() -> None:
    key = Key(source="manual", source_event_id="m1")
    with pytest.raises(dataclasses.FrozenInstanceError):
        key.source = "other"  # type: ignore[misc]
    assert key.source == "manual"


# --- Event / Actor / Basis --------------------------------------------------


def test_event_public_fields() -> None:
    names = [field.name for field in dataclasses.fields(Event)]
    assert names == [
        "source",
        "source_event_id",
        "started_at_s",
        "timezone",
        "actor",
        "event_type",
        "project",
        "summary",
        "source_ref",
        "duration_s",
        "duration_basis",
        "run_id",
    ]
    event = make_event(project="demo")
    assert event.project == "demo"
    assert event.summary == "Разбор ошибок импорта"
    assert event.source_ref == "src://manual/m1"


def test_event_equality_by_value() -> None:
    assert make_event() == make_event()
    assert make_event() != make_event(summary="Другое описание")
    assert make_event(duration_s=0, duration_basis="declared") != make_event()


def test_event_is_immutable() -> None:
    event = make_event()
    with pytest.raises(dataclasses.FrozenInstanceError):
        event.summary = "Изменено"  # type: ignore[misc]
    assert event.summary == "Разбор ошибок импорта"


def test_event_optional_defaults() -> None:
    event = Event(
        source="manual",
        source_event_id="m1",
        started_at_s=1_765_152_000,
        timezone="Europe/Moscow",
        actor="user",
        event_type="manual.note",
        summary="Описание",
        source_ref="src://manual/m1",
    )
    assert event.project is None
    assert event.duration_s is None
    assert event.duration_basis is None
    assert event.run_id is None


def test_event_rejects_unknown_keyword() -> None:
    with pytest.raises(TypeError):
        Event(**{**make_event().__dict__, "raw_payload": "{}"})  # type: ignore[arg-type]


def test_actor_and_basis_literals() -> None:
    assert set(get_args(Actor)) == {"user", "agent", "unknown"}
    assert set(get_args(Basis)) == {"measured", "declared"}


# --- Valid facts ------------------------------------------------------------


def test_manual_unknown_duration_is_valid() -> None:
    assert validate_event(make_event()) is None


def test_manual_known_zero_is_valid() -> None:
    assert validate_event(make_event(duration_s=0, duration_basis="declared")) is None


def test_unknown_actor_and_unknown_type_are_valid() -> None:
    assert (
        validate_event(
            make_event(
                source="github",
                source_event_id="g1",
                actor="unknown",
                event_type="github.review",
                source_ref="https://github.com/example/demo/pull/17",
            )
        )
        is None
    )


def test_valid_start_bounds() -> None:
    assert validate_event(make_event(started_at_s=START_MIN)) is None
    assert validate_event(make_event(started_at_s=END_MAX - 1)) is None
    assert (
        validate_event(
            make_event(
                started_at_s=END_MAX - 100,
                duration_s=100,
                duration_basis="measured",
            )
        )
        is None
    )


# --- Start and duration -----------------------------------------------------


@pytest.mark.parametrize(
    "overrides",
    [
        {"started_at_s": START_MIN - 1},
        {"started_at_s": END_MAX},
        {"started_at_s": True},
        {"started_at_s": 1_765_152_000.0},
        {"started_at_s": "1765152000"},
    ],
)
def test_invalid_start(overrides: dict[str, object]) -> None:
    assert_invalid(make_event(**overrides))


@pytest.mark.parametrize(
    "overrides",
    [
        {"duration_s": -1, "duration_basis": "measured"},
        {"duration_s": None, "duration_basis": "declared"},
        {"duration_s": 60, "duration_basis": None},
        {"duration_s": 60, "duration_basis": "guessed"},
        {"duration_s": False, "duration_basis": "measured"},
        {"duration_s": 1.5, "duration_basis": "measured"},
        {"duration_s": 0, "duration_basis": False},
        {"started_at_s": END_MAX - 1, "duration_s": 2, "duration_basis": "measured"},
    ],
)
def test_invalid_duration(overrides: dict[str, object]) -> None:
    assert_invalid(make_event(**overrides))


# --- Time zone --------------------------------------------------------------


@pytest.mark.parametrize(
    "zone",
    [
        "Mars/Base",
        "localtime",
        "posixrules",
        "right/UTC",
        "posix/UTC",
        "/UTC",
        "../UTC",
        "",
        42,
    ],
)
def test_invalid_timezone(zone: object) -> None:
    assert_invalid(make_event(timezone=zone))


def test_utc_and_installed_zone_are_valid() -> None:
    assert validate_event(make_event(timezone="UTC")) is None
    assert validate_event(make_event(timezone="Europe/Moscow")) is None


# --- Actor, type, project ---------------------------------------------------


@pytest.mark.parametrize("actor", ["root", "USER", "", None, 1])
def test_invalid_actor(actor: object) -> None:
    assert_invalid(make_event(actor=actor))


@pytest.mark.parametrize(
    "event_type",
    [
        "Agent.Run",
        "1abc",
        "_abc",
        "событие",
        "a" * 65,
        "",
        None,
    ],
)
def test_invalid_event_type(event_type: object) -> None:
    assert_invalid(make_event(event_type=event_type))


def test_event_type_length_boundaries() -> None:
    assert validate_event(make_event(event_type="a" + "b" * 63)) is None
    assert_invalid(make_event(event_type="a" + "b" * 64))


@pytest.mark.parametrize("project", ["Demo", "проект", "a" * 65, "", 7])
def test_invalid_project(project: object) -> None:
    assert_invalid(make_event(project=project))


# --- Token fields -----------------------------------------------------------


def test_token_boundaries() -> None:
    longest = "a" * 128
    assert validate_event(make_event(source_event_id=longest, source_ref=f"src://manual/{longest}")) is None
    too_long = "a" * 129
    assert_invalid(make_event(source_event_id=too_long, source_ref=f"src://manual/{too_long}"))
    assert validate_event(make_event(source_event_id="Ab_9.-z", source_ref="src://manual/Ab_9.-z")) is None
    assert_invalid(make_event(source_event_id="-abc", source_ref="src://manual/-abc"))
    assert_invalid(make_event(source_event_id=".abc", source_ref="src://manual/.abc"))
    assert_invalid(make_event(source_event_id="идентификатор", source_ref="src://manual/x"))


# --- Summary ----------------------------------------------------------------


@pytest.mark.parametrize(
    "summary",
    [
        "",
        "a" * 161,
        "Перевод\nстроки",
        " начальный пробел",
        "конечный пробел ",
        None,
        7,
    ],
)
def test_invalid_summary(summary: object) -> None:
    assert_invalid(make_event(summary=summary))


def test_summary_boundaries_and_inner_space() -> None:
    assert validate_event(make_event(summary="ж")) is None
    assert validate_event(make_event(summary="a" * 160)) is None
    assert validate_event(make_event(summary="Два слова внутри")) is None


# --- run_id -----------------------------------------------------------------


def test_run_id_rules() -> None:
    agent = {"actor": "agent", "run_id": "run-1"}
    assert validate_event(make_event(**agent)) is None
    assert validate_event(make_event(actor="agent")) is None
    assert_invalid(make_event(actor="user", run_id="run-1"))
    assert_invalid(make_event(actor="unknown", run_id="run-1"))
    assert_invalid(make_event(actor="agent", run_id="run 1"))
    assert_invalid(make_event(actor="agent", run_id="a" * 129))


# --- Source references ------------------------------------------------------


def test_src_reference_source_must_match() -> None:
    assert_invalid(make_event(source_ref="src://other/m1"))


def test_src_reference_requires_lowercase_scheme() -> None:
    assert_invalid(make_event(source_ref="SRC://manual/m1"))


def test_src_reference_requires_single_token_segment() -> None:
    assert_invalid(make_event(source_ref="src://manual/a/b"))
    assert_invalid(make_event(source_ref="src://manual/"))
    assert_invalid(make_event(source_ref="src://manual"))


def test_manual_reference_token_must_equal_event_id() -> None:
    assert_invalid(make_event(source_ref="src://manual/m2"))


def test_src_reference_token_may_differ_for_other_sources() -> None:
    event = make_event(
        source="activitywatch",
        source_event_id="e1",
        source_ref="src://activitywatch/desktop.bucket3.471",
        event_type="editor.active",
    )
    assert validate_event(event) is None


@pytest.mark.parametrize(
    "reference",
    [
        "https://github.com/example/demo/pull/17",
        "https://github.com/example/demo/issues/1",
    ],
)
def test_github_references_are_valid(reference: str) -> None:
    event = make_event(
        source="github",
        source_event_id="g1",
        event_type="git.commit",
        source_ref=reference,
    )
    assert validate_event(event) is None


@pytest.mark.parametrize(
    "reference",
    [
        "https://github.com/example/demo/pull/17?token=secret-example",
        "https://github.com/example/demo/pull/17#fragment",
        "https://user:pass@github.com/example/demo/pull/17",
        "https://github.com/example/demo/pull/17%2Fextra",
        "https://github.com/example/../demo/pull/17",
        "https://github.com/example/demo/pull/017",
        "https://github.com/example/demo/pull/1234567890123456789",
        "https://gitlab.com/example/demo/pull/17",
        "https://github.com/example/demo/commit/17",
        "file:///home/user/note",
        "https://github.com/example/demo/pull/17/",
        "https://github.com/example/demo/pull/",
        "https://github.com/example/demo/pull/0",
    ],
)
def test_invalid_references(reference: str) -> None:
    event = make_event(
        source="github",
        source_event_id="g1",
        event_type="git.commit",
        source_ref=reference,
    )
    assert_invalid(event)


def test_github_reference_rejected_for_other_source() -> None:
    assert_invalid(make_event(source_ref="https://github.com/example/demo/pull/17"))


# --- Contract surface -------------------------------------------------------


def test_validate_event_rejects_foreign_value() -> None:
    assert_invalid(None)
    assert_invalid({"source": "manual"})


def test_validation_error_is_public_and_machine_coded() -> None:
    assert issubclass(ValidationError, EventLogError)
    assert personal_event_log.ValidationError is ValidationError
    assert str(ValidationError()) == "invalid_input"
