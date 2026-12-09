# Personal Event Log

Personal Event Log is a local, SQLite-backed Python library for recording
normalized activity events and summarizing them by calendar day. It keeps the
original event and its category revision history, and returns the evidence
behind each daily total. Your application supplies the events.

## Installation

Use Python 3.12 or newer. From the repository root, run:

```sh
python -m pip install .
```

The library uses the Python standard library. Time zone lookups use
`zoneinfo` with the system IANA time zone database or an installed `tzdata`
package. If your system has no time zone database, install `tzdata` separately.

## Quick start

This example uses a temporary SQLite file so it can be run repeatedly. To keep
your event log, pass a `Path` in an existing directory outside the temporary
directory.

```python
from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from personal_event_log import Event, EventLog, Key, classify, validate_event

event = Event(
    source="editor",
    source_event_id="session-001",
    started_at_s=int(
        datetime(2026, 3, 2, 14, 0, tzinfo=timezone.utc).timestamp()
    ),
    timezone="America/New_York",
    actor="user",
    event_type="editor.active",
    project="demo",
    summary="Reviewed a patch",
    source_ref="src://editor/session-001",
    duration_s=900,
    duration_basis="measured",
)
key = Key(source=event.source, source_event_id=event.source_event_id)

validate_event(event)
print(classify(event.event_type).category)  # development

with TemporaryDirectory() as directory:
    log = EventLog.open(Path(directory) / "events.sqlite3")
    try:
        print(log.put(event))  # inserted
        print(log.put(event))  # duplicate
        print(log.get(key).effective_category)  # development

        revision = log.set_category(key, "review", expected_revision=0)
        print(revision.revision)  # 1
        print(log.get(key).effective_category)  # review

        report = log.daily_summary(date(2026, 3, 2), "America/New_York")
        print(report.user.event_count)  # 1
        print(report.user.covered_s)  # 900

        entry = report.evidence[0]
        print(entry.source_ref, entry.category, entry.category_revision)
        # src://editor/session-001 review 1
        print(entry.spans[0].end_s - entry.spans[0].start_s)  # 900

        log.set_category(key, None, expected_revision=revision.revision)
        print(log.get(key).effective_category)  # development
    finally:
        log.close()
```

## API behavior

- **Events.** `started_at_s` is an integer POSIX timestamp in seconds. The
  `timezone` field records the event's source time zone. When the duration is
  known, supply `duration_s` and `duration_basis` (`"measured"` or
  `"declared"`). For unknown duration, leave both fields at their default
  value of `None`. Use a short description and keep sensitive content out
  of the event fields.
- **Identity.** `put()` identifies an event by `(source, source_event_id)`.
  Replaying an identical event returns `"duplicate"`. Reusing the key with
  different event fields raises `EventConflictError`.
- **Categories.** `get()` returns the event, the automatic classification,
  the revision history, and the effective category. `set_category()` appends
  a revision. Use `expected_revision=0` for the first change and the latest
  revision number for later changes. A stale revision raises
  `RevisionConflictError`. Passing `None` restores the automatic category.
- **Daily summaries.** `daily_summary()` uses the supplied date and report
  time zone. It clips intervals to that local day and counts overlapping
  seconds once per actor (`user`, `agent`, or `unknown`). Events with
  unknown duration count toward `event_count` and `unknown_duration_count`.
  Evidence includes the source reference, category revision, and UTC spans
  for each included event.

See [SPEC.md](SPEC.md) for the full API contract and data rules.

## Running the tests

With `pytest` available in your environment, run this from the repository root:

```sh
python -m pytest
```
