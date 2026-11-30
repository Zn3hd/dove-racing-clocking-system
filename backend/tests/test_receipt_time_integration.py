"""Queued arrivals keep the time the server received them.

Readers at one loft share a device row lock, so on a slow database a burst of
arrivals is processed one at a time. The arrival time must be the request's
receipt time, not the moment the queued request finally got the lock;
otherwise genuine birds are timed late and flagged `arrival_after_receipt`.
"""
import os
import threading
import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.main import app
from test_postgres_e2e import scenario, make_race, register  # noqa: F401 (fixture)

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"), reason="Disposable PostgreSQL required"
)

LOCK_HOLD_SECONDS = 1.5


def test_arrival_waiting_on_reader_lock_keeps_receipt_time(scenario):
    s = scenario
    admin = s["headers"](s["admin"])
    race = make_race(s)
    entry = register(s, race, s["pigeon_member"], "RFID")
    provision = s["client"].post(f"/devices/{s['device']}/provision", headers=admin)
    assert provision.status_code == 200, provision.text
    with s["engine"].begin() as db:
        # Zero tolerance: any gap between arrival and receipt time is flagged.
        db.execute(text("UPDATE races SET clock_tolerance_seconds=0 WHERE id=:id"), {"id": race})
    assert s["client"].post(f"/races/{race}/activate", headers=admin).status_code == 200

    result = {}

    def send_arrival():
        with TestClient(app) as client:
            result["response"] = client.post(
                f"/devices/{s['device']}/arrivals",
                headers={"X-Device-Token": provision.json()["device_token"]},
                json={"message_id": str(uuid4()), "race_id": race,
                      "ring_uid": f"RFID-{s['ring']}"})

    # Another upload from the same reader holds the device lock.
    with s["engine"].connect() as blocker:
        transaction = blocker.begin()
        blocker.execute(text("SELECT id FROM devices WHERE id=:id FOR UPDATE"), {"id": s["device"]})
        worker = threading.Thread(target=send_arrival)
        worker.start()
        time.sleep(LOCK_HOLD_SECONDS)
        assert worker.is_alive(), "arrival should be waiting on the reader lock"
        transaction.commit()
    worker.join(timeout=30)

    response = result["response"]
    assert response.status_code == 202, response.text
    with s["engine"].connect() as db:
        event = db.execute(text("""
            SELECT c.recorded_at,c.received_at,v.blocking_flags
            FROM clocking_events c JOIN clocking_event_validation v ON v.event_id=c.id
            WHERE c.id=:id AND c.entry_id=:entry
        """), {"id": response.json()["event_id"], "entry": entry}).mappings().one()
    assert event["recorded_at"] == event["received_at"]
    assert "arrival_after_receipt" not in event["blocking_flags"]
    assert "arrival_before_receipt" not in event["blocking_flags"]
