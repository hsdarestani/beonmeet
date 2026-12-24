#!/usr/bin/env python3
"""Exercise the actual queue deadline and state transitions without customer effects."""
import ast
import asyncio
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest.mock import patch

source = Path(__file__).resolve().parents[1] / "app/main.py"
tree = ast.parse(source.read_text())
names = {"_is_queued", "queue_request_expired", "expire_queue_request"}
nodes = [node for node in tree.body if getattr(node, "name", "") in names]
assert len(nodes) == len(names)
now = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
def date(raw):
    return datetime.fromisoformat(raw)
def event_time(event, key):
    value = (event.get(key) or {}).get("dateTime")
    return date(value) if value else None
def job(eid, age, end=3600):
    return {"event_id": eid, "queued_at": (now-timedelta(seconds=age)).isoformat(),
            "req": {"chat_id": "test"}, "meet_url": "https://meet.google.com/test",
            "event": {"id": eid, "start":{"dateTime":(now-timedelta(seconds=age)).isoformat()},
                      "end":{"dateTime":(now+timedelta(seconds=end)).isoformat()}}}
state = {"join_queue": [], "launched_events": {}, "completed_deliveries": {}, "pending_deliveries": {}}
saved, activity_log = [], []
async def save():
    saved.append(len(state["join_queue"]))
async def activity(*args):
    activity_log.append(args)
env = dict(Any=Any, datetime=datetime, timedelta=timedelta, timezone=timezone,
           os=os, state=state, isoparse=date, event_start=lambda e:event_time(e,"start"),
           event_end=lambda e:event_time(e,"end"), save_state=save, activity=activity)
exec(compile(ast.Module(body=nodes,type_ignores=[]),str(source),"exec"),env)
expired, expire = env["queue_request_expired"], env["expire_queue_request"]

async def run():
    with patch.dict(os.environ, {"IMMEDIATE_QUEUE_MAX_WAIT_SECONDS":"300"}):
        fresh = job("manual-fresh",299)
        old = job("manual-old",300)
        assigned = job("manual-assigned",600)
        calendar = job("calendar",1000)
        ended = job("calendar-ended",1000,0)
        missing = job("manual-missing",10); missing.pop("queued_at")
        assert not expired(fresh,now)
        assert expired(old,now) and expired(missing,now)
        assert not expired(calendar,now) and expired(ended,now)
        state["join_queue"] = [old, fresh, assigned]
        state["launched_events"]["manual-assigned"] = {"status":"joining"}
        assert await expire(old,now)
        assert not await expire(old,now)
        assert not await expire(fresh,now)
        assert await expire(assigned,now)
        assert state["join_queue"] == [fresh]
        assert list(state["failed_recordings"]) == ["manual-old"]
        assert state["failed_recordings"]["manual-old"]["reason"] == "queue_expired"
        assert len(activity_log) == 1
        assert state["launched_events"]["manual-assigned"]["status"] == "joining"
    print("IMMEDIATE_QUEUE_DEADLINE_DURABLE_EXPIRY_AND_NO_DOUBLE_FAILURE_PASS")
asyncio.run(run())
