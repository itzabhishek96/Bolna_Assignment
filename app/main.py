from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException

from . import store
from .db import init_schema, pool
from .schemas import CallEvent, CallState, EventAck


@asynccontextmanager
async def lifespan(app: FastAPI):
    pool.open(wait=True)
    init_schema()
    yield
    pool.close()


app = FastAPI(title="Call status service", lifespan=lifespan)


def to_state(row: dict) -> CallState:
    return CallState(
        call_id=row["call_id"],
        status=row["status"],
        status_timestamp=row["status_ts"],
        last_event_id=row["last_event_id"],
        metadata=row["metadata"],
        updated_at=row["updated_at"],
    )


@app.post("/webhooks/call-status", response_model=EventAck)
def receive_event(event: CallEvent):
    # Always 200 for duplicates and stale events: the provider delivered
    # successfully, and a non-2xx would only make it retry.
    duplicate, applied, call = store.record_event(event)
    return EventAck(
        event_id=event.event_id,
        duplicate=duplicate,
        applied=applied,
        call=to_state(call),
    )


@app.get("/calls/{call_id}", response_model=CallState)
def get_call(call_id: str):
    row = store.get_call(call_id)
    if row is None:
        raise HTTPException(status_code=404, detail="call not found")
    return to_state(row)


@app.get("/calls/{call_id}/events")
def get_call_events(call_id: str):
    events = store.list_events(call_id)
    if not events:
        raise HTTPException(status_code=404, detail="call not found")
    return events


@app.get("/health")
def health():
    return {"ok": True}
