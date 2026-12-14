# Call status webhook service

Small FastAPI + Postgres service that takes call status webhooks from a telephony
provider and answers "what state is this call in right now", even when events
arrive duplicated or out of order.

## Running it

Needs Docker (Docker Desktop on Windows/macOS).

```bash
docker compose up --build
```

API is on http://localhost:8000, interactive docs at http://localhost:8000/docs.
The schema is created on startup. `docker compose down -v` wipes the database.

Try it:

```bash
curl -X POST localhost:8000/webhooks/call-status -H 'Content-Type: application/json' \
  -d '{"event_id":"evt_2","call_id":"call_xyz","status":"completed","timestamp":"2024-01-15T10:30:00Z","metadata":{}}'

curl -X POST localhost:8000/webhooks/call-status -H 'Content-Type: application/json' \
  -d '{"event_id":"evt_1","call_id":"call_xyz","status":"in-progress","timestamp":"2024-01-15T10:29:00Z","metadata":{}}'

curl localhost:8000/calls/call_xyz          # still "completed"
curl localhost:8000/calls/call_xyz/events   # both events, in timestamp order
```

### Running the tests

Tests run against a real Postgres (the dedup and ordering rules live in SQL, so
mocking the DB would test nothing useful).

```bash
docker compose up -d db
python -m venv .venv
.venv/Scripts/activate        # Windows; use `source .venv/bin/activate` elsewhere
pip install -r requirements-dev.txt
pytest
```

Note: the tests truncate the tables, so they will clear whatever you posted by hand.

## API

| Method | Path | |
|---|---|---|
| POST | `/webhooks/call-status` | Accept an event. Always 200 for a valid payload, including duplicates and stale events. 422 for invalid payloads. |
| GET | `/calls/{call_id}` | Current state of the call, 404 if never seen. |
| GET | `/calls/{call_id}/events` | Every event received for the call. |

The POST response says what happened, which is handy when debugging provider
behaviour:

```json
{"event_id": "evt_1", "duplicate": false, "applied": false, "call": {"status": "completed", ...}}
```

`applied: false` means the event was stored but did not change the state because
the call had already moved past it.

## Data model

- `call_events` keeps every distinct event we received (primary key `event_id`).
- `calls` keeps one row per call with the current status, its rank, the event
  timestamp and which event set it.

Both are written in the same transaction.

## Key decisions

### Duplicates

`event_id` is the primary key of `call_events`, and the insert is
`INSERT ... ON CONFLICT (event_id) DO NOTHING RETURNING event_id`. If nothing is
returned, the event was already processed, so we skip the state update and return
`duplicate: true` with a 200.

Because this is enforced by a unique constraint and not by a "check, then insert" in
Python, two copies arriving at the same moment are also safe: the second insert waits
for the first transaction and then does nothing. There is a test that fires the same
event from 8 threads and checks that exactly one row is stored.

A duplicate gets a 200, not a 409. The provider delivered successfully, and an error
would just make it retry.

### Ordering

Each status has a rank: `initiated=1, ringing=2, in-progress=3, completed/failed=4`.
The current state only moves forward. The `calls` upsert has

```sql
WHERE (EXCLUDED.status_rank, EXCLUDED.status_ts) > (calls.status_rank, calls.status_ts)
```

so a new event replaces the state only if it has a higher rank, or the same rank and
a later timestamp. A `completed` that arrives before `in-progress` stays `completed`,
and the late `in-progress` is still saved in `call_events` for history.

I order by rank first and timestamp second on purpose. Provider timestamps can be
skewed, and an `in-progress` with a later clock than `completed` should not reopen a
finished call. The lifecycle is a known one-way sequence, so it is a stronger signal
than the clock.

Concurrency: `ON CONFLICT DO UPDATE` locks the call row, so two events for the same
call are applied one after the other and the `WHERE` compares against the latest
committed state. No application-level locking is needed.

### Other choices

- **Plain SQL with psycopg 3 instead of an ORM.** The two queries above are the core
  of the problem, and I wanted them visible and easy to review.
- **Schema created on startup with `CREATE TABLE IF NOT EXISTS`.** Fine for this size.
  A real service would use migrations (Alembic).
- **Timestamps must include a timezone.** A naive timestamp would be read in the
  server's timezone, which makes ordering silently wrong, so it is rejected with a 422.
- **Unknown statuses are rejected (422)** so a typo or a new provider status does not
  get an arbitrary rank.

## Known gaps

- **Both `completed` and `failed` for one call.** They share the terminal rank, so the
  one with the later timestamp wins (on an exact tie, the first one received). Really
  this is an anomaly that should be flagged rather than resolved silently.
- **Same `event_id` with a different payload** is treated as a duplicate and the second
  payload is ignored. It probably points to a provider bug and should be logged or
  alerted on.
- **Metadata** on the call is the metadata of the event that set the current status.
  Metadata from older or late events is only in the event history, not merged.
- **No authentication on the webhook.** Real providers sign their requests (e.g. an
  HMAC header), and that should be verified.
- The tests share the database with the local dev stack instead of using a dedicated
  test database.

## What I'd do with more time

The main thing: **receive first, process second.** Right now the webhook handler
writes the event and updates the state in the request. With more time I would make
the endpoint only persist the raw event (and verify the signature) and return
immediately, then have a worker apply events to `calls`. That keeps the webhook fast
and always available even if the state logic gets heavier (billing hooks,
notifications to customers), and it makes it possible to replay or rebuild call state
from `call_events` after a bug fix.

Smaller items:

- Alembic migrations instead of the startup script.
- Signature verification for the provider.
- Structured logs and metrics for duplicates, stale events and terminal conflicts.
- A separate test database and a CI workflow that runs the tests.
- Cursor pagination on `/calls/{call_id}/events` if calls can have many events.
