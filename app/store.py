from psycopg.types.json import Jsonb

from .db import pool
from .schemas import STATUS_RANK, CallEvent

INSERT_EVENT = """
INSERT INTO call_events (event_id, call_id, status, event_ts, metadata)
VALUES (%(event_id)s, %(call_id)s, %(status)s, %(ts)s, %(metadata)s)
ON CONFLICT (event_id) DO NOTHING
RETURNING event_id
"""

# Only move the call forward: a higher rank always wins, and within the same
# rank the later timestamp wins. Postgres locks the calls row for the
# ON CONFLICT branch, so concurrent events for one call are applied one at a
# time and the WHERE check sees the latest committed state.
UPSERT_CALL = """
INSERT INTO calls (call_id, status, status_rank, status_ts, last_event_id, metadata)
VALUES (%(call_id)s, %(status)s, %(rank)s, %(ts)s, %(event_id)s, %(metadata)s)
ON CONFLICT (call_id) DO UPDATE SET
    status        = EXCLUDED.status,
    status_rank   = EXCLUDED.status_rank,
    status_ts     = EXCLUDED.status_ts,
    last_event_id = EXCLUDED.last_event_id,
    metadata      = EXCLUDED.metadata,
    updated_at    = now()
WHERE (EXCLUDED.status_rank, EXCLUDED.status_ts) > (calls.status_rank, calls.status_ts)
RETURNING *
"""

SELECT_CALL = "SELECT * FROM calls WHERE call_id = %s"


def record_event(event: CallEvent) -> tuple[bool, bool, dict]:
    """Store the event and update the call's state if the event moves it forward.

    Returns (duplicate, applied, current call row).
    """
    params = {
        "event_id": event.event_id,
        "call_id": event.call_id,
        "status": event.status,
        "rank": STATUS_RANK[event.status],
        "ts": event.timestamp,
        "metadata": Jsonb(event.metadata),
    }
    with pool.connection() as conn, conn.transaction():
        inserted = conn.execute(INSERT_EVENT, params).fetchone()
        if inserted is None:
            call = conn.execute(SELECT_CALL, (event.call_id,)).fetchone()
            return True, False, call

        call = conn.execute(UPSERT_CALL, params).fetchone()
        if call is not None:
            return False, True, call

        # Event was stored for history but is older than the current state.
        call = conn.execute(SELECT_CALL, (event.call_id,)).fetchone()
        return False, False, call


def get_call(call_id: str) -> dict | None:
    with pool.connection() as conn:
        return conn.execute(SELECT_CALL, (call_id,)).fetchone()


def list_events(call_id: str) -> list[dict]:
    with pool.connection() as conn:
        return conn.execute(
            "SELECT event_id, status, event_ts, metadata, received_at "
            "FROM call_events WHERE call_id = %s ORDER BY event_ts, received_at",
            (call_id,),
        ).fetchall()
