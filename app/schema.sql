-- Raw log of every event we have accepted. event_id is the dedup key.
CREATE TABLE IF NOT EXISTS call_events (
    event_id    TEXT PRIMARY KEY,
    call_id     TEXT NOT NULL,
    status      TEXT NOT NULL,
    event_ts    TIMESTAMPTZ NOT NULL,
    metadata    JSONB NOT NULL DEFAULT '{}'::jsonb,
    received_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS call_events_call_id_idx ON call_events (call_id, event_ts);

-- Current state per call, derived from call_events.
CREATE TABLE IF NOT EXISTS calls (
    call_id       TEXT PRIMARY KEY,
    status        TEXT NOT NULL,
    status_rank   SMALLINT NOT NULL,
    status_ts     TIMESTAMPTZ NOT NULL,
    last_event_id TEXT NOT NULL,
    metadata      JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
