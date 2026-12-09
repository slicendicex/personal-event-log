"""B-09 regressions: only the whole connection name :memory: is special."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from personal_event_log import EventLog, ValidationError

from fixplan_helpers import make_event, markers


def test_memory_connection_name_and_uris_are_rejected() -> None:
    with pytest.raises(ValidationError) as excinfo:
        EventLog.open(Path(":memory:"))
    assert str(excinfo.value) == "invalid_input"

    with pytest.raises(ValidationError):
        EventLog.open(Path("file:database.db?mode=rwc"))


@pytest.mark.skipif(os.name == "nt", reason="colon is not allowed in file names")
def test_regular_file_named_memory_in_a_directory(tmp_path: Path) -> None:
    path = tmp_path / ":memory:"
    log = EventLog.open(path)
    try:
        assert path.exists()
        assert log.put(make_event()) == "inserted"
    finally:
        log.close()

    reopened = EventLog.open(path)
    try:
        assert reopened.put(make_event()) == "duplicate"
        assert markers(path)[1] == 1
    finally:
        reopened.close()
