from concurrent.futures import ThreadPoolExecutor

from app.db import pool


def event(event_id, status, ts, call_id="call_1", **metadata):
    return {
        "event_id": event_id,
        "call_id": call_id,
        "status": status,
        "timestamp": ts,
        "metadata": metadata,
    }


def post(client, payload):
    resp = client.post("/webhooks/call-status", json=payload)
    assert resp.status_code == 200, resp.text
    return resp.json()


def current_status(client, call_id="call_1"):
    resp = client.get(f"/calls/{call_id}")
    assert resp.status_code == 200, resp.text
    return resp.json()["status"]


def test_happy_path(client):
    post(client, event("e1", "initiated", "2024-01-15T10:00:00Z"))
    post(client, event("e2", "ringing", "2024-01-15T10:00:05Z"))
    post(client, event("e3", "in-progress", "2024-01-15T10:00:10Z"))
    post(client, event("e4", "completed", "2024-01-15T10:05:00Z"))

    assert current_status(client) == "completed"


def test_duplicate_event_is_ignored(client):
    first = post(client, event("e1", "ringing", "2024-01-15T10:00:05Z"))
    second = post(client, event("e1", "ringing", "2024-01-15T10:00:05Z"))

    assert first["duplicate"] is False and first["applied"] is True
    assert second["duplicate"] is True and second["applied"] is False
    assert len(client.get("/calls/call_1/events").json()) == 1


def test_duplicate_of_old_event_does_not_roll_back_state(client):
    post(client, event("e1", "ringing", "2024-01-15T10:00:05Z"))
    post(client, event("e2", "completed", "2024-01-15T10:05:00Z"))
    # provider redelivers the ringing event after the call finished
    post(client, event("e1", "ringing", "2024-01-15T10:00:05Z"))

    assert current_status(client) == "completed"


def test_completed_before_in_progress(client):
    post(client, event("e4", "completed", "2024-01-15T10:05:00Z"))
    late = post(client, event("e3", "in-progress", "2024-01-15T10:00:10Z"))

    assert late["applied"] is False
    assert late["call"]["status"] == "completed"
    assert current_status(client) == "completed"
    # the late event is still kept in the history
    statuses = [e["status"] for e in client.get("/calls/call_1/events").json()]
    assert statuses == ["in-progress", "completed"]


def test_status_rank_beats_skewed_timestamp(client):
    # in-progress carries a later timestamp than completed (clock skew).
    # A finished call must not go back to in-progress.
    post(client, event("e4", "completed", "2024-01-15T10:05:00Z"))
    post(client, event("e3", "in-progress", "2024-01-15T10:06:00Z"))

    assert current_status(client) == "completed"


def test_fully_shuffled_events(client):
    for e in [
        event("e3", "in-progress", "2024-01-15T10:00:10Z"),
        event("e1", "initiated", "2024-01-15T10:00:00Z"),
        event("e5", "failed", "2024-01-15T10:01:00Z"),
        event("e2", "ringing", "2024-01-15T10:00:05Z"),
    ]:
        post(client, e)

    assert current_status(client) == "failed"


def test_calls_are_independent(client):
    post(client, event("a1", "completed", "2024-01-15T10:05:00Z", call_id="call_a"))
    post(client, event("b1", "ringing", "2024-01-15T10:00:05Z", call_id="call_b"))

    assert current_status(client, "call_a") == "completed"
    assert current_status(client, "call_b") == "ringing"


def test_concurrent_duplicates_store_one_event(client):
    payload = event("e1", "ringing", "2024-01-15T10:00:05Z")
    with ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(lambda _: post(client, payload), range(8)))

    assert sum(not r["duplicate"] for r in results) == 1
    with pool.connection() as conn:
        count = conn.execute("SELECT count(*) AS n FROM call_events").fetchone()["n"]
    assert count == 1


def test_concurrent_out_of_order_events(client):
    events = [
        event("e1", "initiated", "2024-01-15T10:00:00Z"),
        event("e2", "ringing", "2024-01-15T10:00:05Z"),
        event("e3", "in-progress", "2024-01-15T10:00:10Z"),
        event("e4", "completed", "2024-01-15T10:05:00Z"),
    ] * 3
    with ThreadPoolExecutor(max_workers=8) as ex:
        list(ex.map(lambda e: post(client, e), reversed(events)))

    assert current_status(client) == "completed"


def test_unknown_call_returns_404(client):
    assert client.get("/calls/nope").status_code == 404


def test_invalid_status_is_rejected(client):
    resp = client.post(
        "/webhooks/call-status", json=event("e1", "answered", "2024-01-15T10:00:00Z")
    )
    assert resp.status_code == 422


def test_timestamp_without_timezone_is_rejected(client):
    resp = client.post(
        "/webhooks/call-status", json=event("e1", "ringing", "2024-01-15T10:00:00")
    )
    assert resp.status_code == 422
