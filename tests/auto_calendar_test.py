#!/usr/bin/env python3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAIN = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
I18N = (ROOT / "app" / "i18n.py").read_text(encoding="utf-8")

required_main = [
    'USER_TOKEN_DIR = DATA_DIR / "google-tokens"',
    '"https://www.googleapis.com/auth/calendar.calendarlist.readonly"',
    'def personal_calendar_scopes_ready',
    'Never fall back to the legacy shared bot token',
    'return google_token_file(chat_id)',
    'def _calendar_entries',
    'service.calendarList().list(',
    'all_calendars = chat_id is not None',
    'def google_token_file',
    'def calendar_connected',
    'def auto_join_enabled',
    'def calendar_auth_url',
    'def event_declined_by_owner',
    'def same_meeting_inflight',
    'async def maybe_launch_calendar_event',
    'state.setdefault("auto_join_all", {})',
    '"auto_calendar"',
    'uuid.uuid5(',
    'event["google_calendar_id"] = calendar_id',
    'event["id"] = f"auto-{stable_event_key}"',
    'if source_event.get("status") == "cancelled" or event_declined_by_owner(source_event):',
    'google_token_file(chat_id).write_text(creds.to_json())',
    'globals()["state"].setdefault("auto_join_all", {})[chat_id] = True',
    'if not await asyncio.to_thread(is_premium, str(chat_id)):',
    'Premium required for All meetings',
    'await send_subscription_offer(chat_id, "auto_premium_only")',
]
for needle in required_main:
    assert needle in MAIN, f"missing auto calendar invariant: {needle}"

assert I18N.count('"auto_enabled"') == 3
assert I18N.count('"auto_disabled"') == 3
assert I18N.count('"auto_connect"') == 3
assert I18N.count('"auto_premium_only"') == 3
assert I18N.count('"auto_premium_status"') == 3
assert I18N.count('"auto":') == 3, "old keyboard labels are retained only to handle stale Telegram keyboards"
assert 'BUTTON_ACTIONS[_labels["auto"]] = "/auto"' in I18N

print("AUTO_CALENDAR_TEST_PASS")

assert 'if ADMINUSER and str(chat_id) == ADMINUSER and TOKEN_FILE.exists()' not in MAIN

# Automatic mode must never turn itself off when /auto is tapped repeatedly.
assert 'enabled = not auto_join_enabled(chat_id)' not in MAIN
assert 'def auto_calendar_status_message' in MAIN
assert '"status": "reconnect"' in MAIN
assert 'if calendar_count and calendar_failures == calendar_count:' in MAIN
assert 'calendar_scan_status[chat_id]' in MAIN
assert 'Google Calendar event listing failed for all calendars' in MAIN
assert 'av==18.1.0' in (ROOT / "app" / "requirements.txt").read_text(encoding="utf-8")
print("AUTO_CALENDAR_AND_TRANSCRIPTION_DEPENDENCY_FIX_PASS")


# Verify that a worker transport failure does not silently discard an
# immediate or calendar join. Both a busy worker and an unreachable worker
# must enter the existing durable queue; 202 means only accepted, not admitted.
import ast
import asyncio
from typing import Any

module = ast.parse(MAIN)
launch_node = next(node for node in module.body if isinstance(node, ast.AsyncFunctionDef) and node.name == "launch_meeting")

async def _allowed(*args, **kwargs):
    return True

async def _ignore_text(*args, **kwargs):
    return None

for accepted, busy in ((False, False), (False, True), (True, False)):
    queued, notifications, activities = [], [], []

    async def dispatch(*args, **kwargs):
        return accepted, busy, "free-1" if accepted else ""

    async def enqueue(*args, **kwargs):
        queued.append((args, kwargs))

    async def send_text(chat_id, message, **kwargs):
        notifications.append(message)

    async def activity(*args, **kwargs):
        activities.append((args, kwargs))

    env = {
        "activity": activity,
        "Any": Any,
        "asyncio": asyncio,
        "is_premium": lambda chat_id: False,
        "_queue_event_id": lambda event: event["id"],
        "_free_recording_allowed": _allowed,
        "_paid_recording_allowed": _allowed,
        "_dispatch_meeting": dispatch,
        "enqueue_meeting": enqueue,
        "tg_text": send_text,
        "t": lambda chat_id, key, **kwargs: key,
    }
    exec(compile(ast.fix_missing_locations(ast.Module(body=[launch_node], type_ignores=[])), "app/main.py", "exec"), env)
    outcome = asyncio.run(env["launch_meeting"](
        {"id": "manual-regression-test"}, {"chat_id": "1234"}, "https://meet.google.com/abc-defg-hij"
    ))
    assert outcome is accepted
    assert len(activities) == (1 if accepted else 0)
    if accepted:
        assert activities[0][0][1] == "joining"
    assert len(queued) == (0 if accepted else 1), (accepted, busy, queued)
    if not accepted:
        assert queued[0][0][-1] is False
        assert queued[0][1]["notify"] is True
        assert not notifications, "queue notification is owned by enqueue_meeting"
    else:
        assert notifications == ["launch_free"], notifications

print("DISPATCH_FAILURE_DURABLE_RETRY_TEST_PASS")


# Manual /now must not launch duplicate Chrome tabs for repeated Meet links.
# It must also allow retries after a genuinely stale failed launch.
import ast
from datetime import datetime, timedelta, timezone
from dateutil.parser import isoparse

module = ast.parse(MAIN)
helpers = {
    node.name: node for node in module.body
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
}
import asyncio
import re
from types import SimpleNamespace

node = helpers["manual_join_blocker"]
lane = "http://recorder:9000"
running = 0
probes = 0
class CapacityError(Exception):
    pass

class Capacity:
    def __init__(self, **kwargs):
        pass
    async def __aenter__(self):
        return self
    async def __aexit__(self, *args):
        pass
    async def get(self, url):
        global probes
        probes += 1
        assert url == lane + "/capacity"
        if running is None:
            raise CapacityError("offline")
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"data":{"runningJobs":running}})

async def save():
    pass

env = {"activity":_ignore_text,"datetime":datetime,"timezone":timezone,"timedelta":timedelta,"isoparse":isoparse,
       "state":{},"shared_chrome_dispatch_lock":asyncio.Lock(),"re":re,
       "FREE_WORKER_URLS":[lane],"PREMIUM_WORKER_URLS":[lane],"save_state":save,
       "httpx":SimpleNamespace(AsyncClient=Capacity,HTTPError=CapacityError)}
exec(compile(ast.Module(body=[node],type_ignores=[]),"app/main.py","exec"),env)
meet = "https://meet.google.com/abc-defg-hij"

def seed(status, **extra):
    job = {"chat_id":"owner","meet_url":meet,"status":status,"worker_url":lane,**extra}
    env["state"].clear()
    env["state"]["launched_events"] = {"manual-test":job}
    return job

def check(chat="owner"):
    return asyncio.run(env["manual_join_blocker"](chat,meet))

job=seed("joining")
assert check("other") is None and probes == 0
assert check() is None and job["status"] == "failed"
assert env["state"]["failed_recordings"]["manual-test"]["reason"] == "worker_idle_before_manual_retry"
assert check() is None
running=1
assert seed("joining") and check()=="join_already_processing"
assert seed("waiting_for_admission") and check()=="waiting_admission"
assert seed("recording") and check()=="join_capture_in_progress"
assert seed("capturing") and check()=="join_capture_in_progress"
running=None
assert seed("joining") and check()=="join_already_processing"
assert seed("reserved") and check()=="join_already_processing"
seed("failed")
env["state"]["join_queue"]=[{"req":{"chat_id":"owner"},"meet_url":meet}]
assert check()=="join_already_queued"
assert "await manual_join_blocker(chat_id, meet_url)" in MAIN
assert '"joining": timedelta(minutes=20)' in MAIN
assert '"recording": timedelta(hours=6)' in MAIN
assert I18N.count('"join_already_processing"') == 3
print("MANUAL_JOIN_DEDUP_AND_STALE_CLEANUP_TEST_PASS")
