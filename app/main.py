import asyncio
import base64
import copy
import fcntl
import json
import os
import re
import secrets
import shutil
import subprocess
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from urllib.parse import quote, urlparse

import httpx
from dateutil.parser import isoparse
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build

from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html, get_swagger_ui_oauth2_redirect_html
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response
import landing_metrics
from site_pages import api_document, document, message_page, PRIVACY_FA, TERMS_FA, ANALYTICS_EN
from landing_page import ASSETS as LANDING_ASSETS, render_landing
from state_store import DurableStateStore
from recording_handoff import persist_source, recording_key, verified_duration
from db_compat import is_postgres
from hetzner_autoscaler import router as autoscaler_router, autoscale_loop, enabled as autoscaler_enabled, profile_status
from scaling_policy import order_queue
from billing_policy import PUBLIC_PLAN_CODES, PUBLIC_PLANS, plan_description
from i18n import (
    BUTTON_ACTIONS,
    DEFAULT_LANGUAGE,
    LANGUAGE_BUTTONS,
    SUPPORTED_LANGUAGES,
    menu as i18n_menu,
    normalize_language,
    profile as i18n_profile,
    tr as i18n_tr,
)

from admin_panel import (
    PLANS,
    _esc,
    _layout,
    _require_admin,
    activate_subscription,
    credit_purchase,
    recording_credit_info,
    create_payment_intent,
    find_recording_for_artifact,
    free_recording_entitlement,
    paid_recording_entitlement,
    paid_sales_capacity,
    get_payment_intent,
    init_db,
    is_premium,
    make_admin_login_url,
    mark_payment_paid,
    next_subscription_period,
    record_recording,
    record_request,
    record_user_activity,
    router as admin_router,
    subscription_info,
    touch_user,
    was_premium_at,
)

app = FastAPI(title="BeOnMeet Controller", docs_url=None, redoc_url=None)
app.include_router(admin_router)
app.include_router(autoscaler_router)

DATA_DIR = Path(os.environ.get("BEONMEET_DATA_DIR", "/data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
STATE_FILE = DATA_DIR / "state.json"
TOKEN_FILE = DATA_DIR / "google-token.json"
USER_TOKEN_DIR = DATA_DIR / "google-tokens"
USER_TOKEN_DIR.mkdir(parents=True, exist_ok=True)
STATE_STORE = DurableStateStore(STATE_FILE)

BOT_EMAIL = os.environ.get("BOT_EMAIL", "meetrecorderbot@gmail.com")
DOMAIN = os.environ.get("DOMAIN", "beonmeet.smarbiz.sbs")
GOOGLE_CLIENT_ID = os.environ["GOOGLE_CLIENT_ID"]
GOOGLE_CLIENT_SECRET = os.environ["GOOGLE_CLIENT_SECRET"]
GOOGLE_REDIRECT_URI = os.environ.get("GOOGLE_REDIRECT_URI", f"https://{DOMAIN}/auth/google/callback")
TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
ADMINUSER = os.environ.get("ADMINUSER", "").strip()
TELEGRAM_API_BASE = os.environ.get("TELEGRAM_API_BASE", "https://api.telegram.org").rstrip("/")
MEETING_BOT_URL = os.environ.get("MEETING_BOT_URL", "http://meeting-bot:3000").rstrip("/")
FREE_MEETING_BOT_URL = os.environ.get("FREE_MEETING_BOT_URL", MEETING_BOT_URL).rstrip("/")
PREMIUM_MEETING_BOT_URL = os.environ.get("PREMIUM_MEETING_BOT_URL", FREE_MEETING_BOT_URL).rstrip("/")


def _worker_urls(env_name: str, fallback: str) -> list[str]:
    raw = os.environ.get(env_name, "").strip()
    values = [item.strip().rstrip("/") for item in raw.split(",") if item.strip()]
    return values or [fallback]


FREE_WORKER_URLS = _worker_urls("FREE_WORKER_URLS", FREE_MEETING_BOT_URL)
PREMIUM_WORKER_URLS = _worker_urls("PREMIUM_WORKER_URLS", PREMIUM_MEETING_BOT_URL)
FREE_MEETING_SLOTS = int(os.environ.get("FREE_MEETING_SLOTS", "5"))
PREMIUM_MEETING_SLOTS = int(os.environ.get("PREMIUM_MEETING_SLOTS", "3"))
# One fragile Chrome CDP instance currently serves five advertised slots.
# Until each production slot has its own verified isolated browser, serialize
# joining into a single Chrome worker. Separate worker URLs can each use one.
# Zero explicitly disables this guard after independent-browser E2E QA.
SHARED_CHROME_MAX_ACTIVE = max(0, min(16, int(os.environ.get("SHARED_CHROME_MAX_ACTIVE", "1"))))

# Browser/CDP health alone cannot prove authenticated Google Meet admission.
# An on-host monitor writes atomic, short-lived per-lane signed-in status.
# Fail closed when enabled; never send a customer to a Guest-only Chrome.
WORKER_AUTH_GUARD_ENABLED = os.environ.get("WORKER_AUTH_GUARD_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
WORKER_AUTH_STATE_FILE = Path(os.environ.get("WORKER_AUTH_STATE_FILE", str(DATA_DIR / "worker-auth-readiness.json")))
WORKER_AUTH_MAX_AGE_SECONDS = max(60, min(900, int(os.environ.get("WORKER_AUTH_MAX_AGE_SECONDS", "360"))))


def _recorder_auth_ready(base_url: str) -> bool:
    if not WORKER_AUTH_GUARD_ENABLED:
        return True
    try:
        document = json.loads(WORKER_AUTH_STATE_FILE.read_text(encoding="utf-8"))
        entry = (document.get("workers") or {}).get(base_url)
        if not isinstance(entry, dict) or entry.get("ready") is not True:
            return False
        checked_at = float(entry.get("checked_at") or 0)
        if checked_at <= float(state.get("lane_history", {}).get(base_url, {}).get("recheck_after", 0)):
            return False
        age = datetime.now(timezone.utc).timestamp() - checked_at
        return 0 <= age <= WORKER_AUTH_MAX_AGE_SECONDS
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return False

@contextmanager
def _worker_auth_dispatch_lease(base_url: str):
    """Prevent an idle-browser probe from overlapping a new recording."""
    url = urlparse(base_url)
    if not WORKER_AUTH_GUARD_ENABLED or url.hostname != "127.0.0.1" or not url.port:
        yield True
        return
    lock = WORKER_AUTH_STATE_FILE.with_name(f"worker-auth-{url.port}.lock")
    try:
        descriptor = lock.open("rb")
    except FileNotFoundError:
        # The previous monitor version has no coordination files. During rollout
        # install those files before starting the new monitor.
        yield True
        return
    except OSError:
        yield False
        return
    with descriptor:
        try:
            fcntl.flock(descriptor.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
        else:
            yield True


INTERNAL_SECRET = os.environ["INTERNAL_SECRET"]
RECORDING_ROOT = Path(os.environ.get("RECORDING_TMP_DIR", "/recordings")).resolve()
RECORDING_SPOOL = (DATA_DIR / "recording-spool").resolve()
RECORDING_SPOOL.mkdir(parents=True, exist_ok=True)
DELIVERY_CONCURRENCY = max(1, min(5, int(os.environ.get("DELIVERY_CONCURRENCY", "5"))))
MEDIA_SEMAPHORE = asyncio.Semaphore(1)
DOWNLOAD_ROOT = DATA_DIR / "recording-downloads"
DOWNLOAD_ROOT.mkdir(parents=True, exist_ok=True)
PENDING_DELIVERY_MAX_ATTEMPTS = max(8, min(32, int(os.environ.get("PENDING_DELIVERY_MAX_ATTEMPTS", "16"))))
FREE_DOWNLOAD_TTL_HOURS = max(
    1,
    int(os.environ.get("FREE_DOWNLOAD_TTL_HOURS", os.environ.get("DOWNLOAD_TTL_HOURS", "24"))),
)
PREMIUM_DOWNLOAD_TTL_HOURS = max(1, int(os.environ.get("PREMIUM_DOWNLOAD_TTL_HOURS", "72")))
BOT_DISPLAY_NAME = os.environ.get("BOT_DISPLAY_NAME", "BeOnMeet Recorder")
CALENDAR_POLL_SECONDS = int(os.environ.get("CALENDAR_POLL_SECONDS", "30"))
# Closed until genuine end-to-end automatic-calendar QA has passed.
AUTO_ALL_MEETINGS_ENABLED = os.environ.get("AUTO_ALL_MEETINGS_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
PAYMENT_STATUS_URL = os.environ.get(
    "PAYMENT_STATUS_URL",
    "https://pay.hamooncloud.ir/payments/beonmeet/status",
)
TRANSCRIPTION_SEMAPHORE = asyncio.Semaphore(
    max(1, int(os.environ.get("TRANSCRIPTION_CONCURRENCY", "1")))
)

MEET_RE = re.compile(r"(?:https?://)?(?:www\.)?meet\.google\.com/[a-z]{3}-[a-z]{4}-[a-z]{3}(?:\?[^\s]*)?", re.I)
LEGACY_SCOPES = ["https://www.googleapis.com/auth/calendar.events.readonly"]
PERSONAL_SCOPES = [
    "https://www.googleapis.com/auth/calendar.events.readonly",
    "https://www.googleapis.com/auth/calendar.calendarlist.readonly",
]
SCOPES = LEGACY_SCOPES

state_lock = asyncio.Lock()
queue_mutation_lock = asyncio.Lock()
# Distinct from queue_mutation_lock: direct /now and queued dispatch must
# never enter the *same* Chrome concurrently before isolated pools are ready.
shared_chrome_dispatch_lock = asyncio.Lock()
worker_health_cache: dict[str, bool] = {}
remote_worker_cache: dict[str, dict[str, Any]] = {}
# Runtime diagnostics are intentionally kept out of the durable OAuth/meeting state.
calendar_scan_status: dict[str, dict[str, Any]] = {}
_whisper_model = None
_whisper_recovery_model = None
active_delivery_jobs = 0
delivery_locks: dict[str, asyncio.Lock] = {}
delivery_tasks: dict[str, asyncio.Task[Any]] = {}
delivery_task_stages: dict[str, str] = {}
premium_recovery_tasks: dict[str, asyncio.Task[Any]] = {}
state: dict[str, Any] = {
    "telegram_offset": 0,
    "requests": {},
    "launched_events": {},
    "join_queue": [],
    "remote_claims": {},
    "oauth_state": None,
    "oauth_states": {},
    "auto_join_all": {},
    "auto_registered_events": {},
    "user_languages": {},
    "pending_deliveries": {},
    "completed_deliveries": {},
    "failed_recordings": {},
    "recording_downloads": {},
    "premium_recoveries": {},
    "free_limit_notified": {},
}


def load_state() -> None:
    global state
    loaded, source = STATE_STORE.load()
    if isinstance(loaded, dict):
        state.update(loaded)
    state.setdefault("join_queue", [])
    state.setdefault("requests", {})
    state.setdefault("launched_events", {})
    state.setdefault("remote_claims", {})
    state.setdefault("telegram_offset", 0)
    state.setdefault("oauth_state", None)
    state.setdefault("oauth_states", {})
    state.setdefault("auto_join_all", {})
    state.setdefault("auto_registered_events", {})
    state.setdefault("user_languages", {})
    state.setdefault("pending_deliveries", {})
    state.setdefault("failed_recordings", {})
    state.setdefault("completed_deliveries", {})
    state.setdefault("recording_downloads", {})
    state.setdefault("premium_recoveries", {})
    state.setdefault("free_limit_notified", {})
    if not AUTO_ALL_MEETINGS_ENABLED:
        prior_auto = state.setdefault("auto_join_all", {})
        if any(prior_auto.values()):
            for key in prior_auto:
                prior_auto[key] = False
            STATE_STORE.save(state)
            print("Previously enabled All Meetings settings were disabled; Google tokens preserved", flush=True)
    print(f"controller state loaded from {source}", flush=True)


def save_state_sync() -> None:
    STATE_STORE.save(state)


async def save_state() -> None:
    async with state_lock:
        # Snapshot in the event loop; other jobs can mutate their own state
        # while the disk/Redis write runs in a background thread.
        snapshot = copy.deepcopy(state)
        await asyncio.to_thread(STATE_STORE.save, snapshot)


def normalize_meet_url(url: str) -> str:
    match = MEET_RE.search(url or "")
    if not match:
        return ""
    raw = match.group(0).split("?")[0].lower()
    raw = re.sub(r"^https?://", "", raw)
    if raw.startswith("www."):
        raw = raw[4:]
    return f"https://{raw}"


async def telegram(method: str, data: dict[str, Any] | None = None, files: dict[str, Any] | None = None) -> dict[str, Any]:
    url = f"{TELEGRAM_API_BASE}/bot{TELEGRAM_BOT_TOKEN}/{method}"
    timeout = httpx.Timeout(1800.0, connect=30.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(url, data=data, files=files)
        response.raise_for_status()
        payload = response.json()
        if not payload.get("ok"):
            raise RuntimeError(payload)
        return payload


def user_language(chat_id: int | str) -> str:
    return normalize_language(
        str(state.setdefault("user_languages", {}).get(str(chat_id)) or ""),
        default=DEFAULT_LANGUAGE,
    )


async def set_user_language(chat_id: int | str, language: str) -> str:
    lang = normalize_language(language)
    state.setdefault("user_languages", {})[str(chat_id)] = lang
    await save_state()
    return lang


def t(chat_id: int | str, key: str, **kwargs: Any) -> str:
    return i18n_tr(user_language(chat_id), key, **kwargs)


def telegram_reply_keyboard(chat_id: int | str) -> dict[str, Any]:
    labels = i18n_menu(user_language(chat_id))
    rows = [
        [{"text": labels["new"]}, {"text": labels["premium"]}],
        [{"text": labels["help"]}, {"text": labels["support"]}],
        [{"text": labels["language"]}],
    ]
    if ADMINUSER and str(chat_id) == ADMINUSER:
        rows.append([{"text": labels["admin"]}])
    return {
        "keyboard": rows,
        "resize_keyboard": True,
        "is_persistent": True,
        "input_field_placeholder": labels["placeholder"],
    }


def telegram_language_keyboard() -> dict[str, Any]:
    return {
        "keyboard": [[
            {"text": LANGUAGE_BUTTONS["fa"]},
            {"text": LANGUAGE_BUTTONS["en"]},
            {"text": LANGUAGE_BUTTONS["de"]},
        ]],
        "resize_keyboard": True,
        "one_time_keyboard": True,
    }


async def tg_text(
    chat_id: int | str,
    text: str,
    with_menu: bool = False,
    reply_markup: dict[str, Any] | None = None,
) -> None:
    data: dict[str, Any] = {
        "chat_id": str(chat_id),
        "text": text,
        "disable_web_page_preview": "true",
    }
    if reply_markup is not None:
        data["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)
    elif with_menu:
        data["reply_markup"] = json.dumps(telegram_reply_keyboard(chat_id), ensure_ascii=False)
    await telegram("sendMessage", data)


async def send_subscription_offer(chat_id: int | str, message_key: str = "premium_offer") -> None:
    lang = user_language(chat_id)
    rows = []
    for code, text_key in (
        ("basic", "plan_basic"), ("pro", "plan_pro"), ("business", "plan_business")
    ):
        # The tiny shared VPS has a finite paid subscription budget. Do not
        # show clickable checkout links after it has been sold.
        try:
            intent = await asyncio.to_thread(create_payment_intent, str(chat_id), code)
        except ValueError:
            continue
        rows.append([{
            "text": i18n_tr(lang, text_key),
            "url": f"https://pay.hamooncloud.ir/payments/beonmeet/start?intent={intent['intent']}",
        }])
    if not rows:
        await tg_text(chat_id, t(chat_id, "sales_paused"), with_menu=True)
        return
    await telegram(
        "sendMessage",
        {
            "chat_id": str(chat_id),
            "text": t(chat_id, message_key) + (("\n\n" + t(chat_id, "plan_rules_short")) if message_key != "premium_offer" else ""),
            "reply_markup": json.dumps({"inline_keyboard": rows}, ensure_ascii=False),
        },
    )

async def setup_telegram_profile() -> None:
    try:
        for lang in SUPPORTED_LANGUAGES:
            profile = i18n_profile(lang)
            language_payload = {"language_code": lang}
            await telegram("setMyDescription", {
                **language_payload,
                "description": profile["description"],
            })
            await telegram("setMyShortDescription", {
                **language_payload,
                "short_description": profile["short"],
            })
            public_commands = [
                {"command": "start", "description": profile["commands"]["start"]},
                {"command": "credits", "description": profile["commands"]["credits"]},
                {"command": "new", "description": profile["commands"]["new"]},
                {"command": "language", "description": profile["commands"]["language"]},
                {"command": "support", "description": profile["commands"]["support"]},
            ]
            await telegram("setMyCommands", {
                "scope": json.dumps({"type": "all_private_chats"}),
                "language_code": lang,
                "commands": json.dumps(public_commands, ensure_ascii=False),
            })

        # Persian is the default Telegram profile for accounts without a language override.
        default_profile = i18n_profile(DEFAULT_LANGUAGE)
        await telegram("setMyDescription", {
            "description": default_profile["description"],
        })
        await telegram("setMyShortDescription", {
            "short_description": default_profile["short"],
        })
        default_commands = [
            {"command": "start", "description": default_profile["commands"]["start"]},
            {"command": "credits", "description": default_profile["commands"]["credits"]},
            {"command": "new", "description": default_profile["commands"]["new"]},
            {"command": "language", "description": default_profile["commands"]["language"]},
            {"command": "support", "description": default_profile["commands"]["support"]},
        ]
        await telegram("setMyCommands", {
            "scope": json.dumps({"type": "all_private_chats"}),
            "commands": json.dumps(default_commands, ensure_ascii=False),
        })
        await telegram("setChatMenuButton", {
            "menu_button": json.dumps({"type": "commands"})
        })

        if ADMINUSER:
            for lang in SUPPORTED_LANGUAGES:
                profile = i18n_profile(lang)
                admin_commands = [
                    {"command": "start", "description": profile["commands"]["start"]},
                    {"command": "credits", "description": profile["commands"]["credits"]},
                    {"command": "new", "description": profile["commands"]["new"]},
                    {"command": "language", "description": profile["commands"]["language"]},
                    {"command": "support", "description": profile["commands"]["support"]},
                    {"command": "admin", "description": profile["commands"]["admin"]},
                ]
                await telegram("setMyCommands", {
                    "scope": json.dumps({"type": "chat", "chat_id": int(ADMINUSER)}),
                    "language_code": lang,
                    "commands": json.dumps(admin_commands, ensure_ascii=False),
                })
            await telegram("setChatMenuButton", {
                "chat_id": int(ADMINUSER),
                "menu_button": json.dumps({"type": "commands"}),
            })
    except Exception as exc:
        print("telegram profile setup error:", repr(exc), flush=True)


def google_flow(
    state_value: str | None = None,
    scopes: list[str] | None = None,
) -> Flow:
    cfg = {
        "web": {
            "client_id": GOOGLE_CLIENT_ID,
            "client_secret": GOOGLE_CLIENT_SECRET,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [GOOGLE_REDIRECT_URI],
        }
    }
    flow = Flow.from_client_config(
        cfg,
        scopes=scopes or LEGACY_SCOPES,
        state=state_value,
    )
    flow.redirect_uri = GOOGLE_REDIRECT_URI
    return flow


def _safe_chat_id(chat_id: int | str) -> str:
    value = str(chat_id or "").strip()
    if not re.fullmatch(r"-?\d{1,20}", value):
        raise ValueError("invalid Telegram chat id")
    return value


def google_token_file(chat_id: int | str) -> Path:
    return USER_TOKEN_DIR / f"{_safe_chat_id(chat_id)}.json"


def _calendar_token_path(chat_id: int | str | None = None) -> Path:
    if chat_id is None:
        return TOKEN_FILE
    # Personal calendar features must always use the OAuth token created for
    # this exact Telegram user. Never fall back to the legacy shared bot token.
    return google_token_file(chat_id)


def personal_calendar_scopes_ready(chat_id: int | str) -> bool:
    path = google_token_file(chat_id)
    if not path.exists():
        return False
    try:
        payload = json.loads(path.read_text())
        granted = set(payload.get("scopes") or [])
    except Exception:
        return False
    return set(PERSONAL_SCOPES).issubset(granted)


def calendar_connected(chat_id: int | str | None = None) -> bool:
    token_path = _calendar_token_path(chat_id)
    if not token_path.exists():
        return False
    if chat_id is not None and token_path == google_token_file(chat_id):
        return personal_calendar_scopes_ready(chat_id)
    return True


def auto_join_enabled(chat_id: int | str) -> bool:
    return AUTO_ALL_MEETINGS_ENABLED and bool(state.setdefault("auto_join_all", {}).get(str(chat_id)))


def calendar_auth_url(chat_id: int | str) -> str:
    return f"https://{DOMAIN}/auth/google?chat_id={quote(_safe_chat_id(chat_id))}"


def load_google_credentials(chat_id: int | str | None = None) -> Credentials | None:
    token_path = _calendar_token_path(chat_id)
    if not token_path.exists():
        return None
    scopes = PERSONAL_SCOPES if chat_id is not None and token_path == google_token_file(chat_id) else LEGACY_SCOPES
    creds = Credentials.from_authorized_user_file(str(token_path), scopes)
    if creds.expired and creds.refresh_token:
        creds.refresh(GoogleRequest())
        token_path.write_text(creds.to_json())
    return creds


def _calendar_entries(service: Any, *, all_calendars: bool) -> list[dict[str, Any]]:
    if not all_calendars:
        return [{"id": "primary", "primary": True}]

    entries: list[dict[str, Any]] = []
    page_token = None
    while True:
        result = service.calendarList().list(
            maxResults=250,
            pageToken=page_token,
            showDeleted=False,
            showHidden=True,
        ).execute()
        for item in result.get("items", []):
            calendar_id = str(item.get("id") or "").strip()
            if calendar_id and not item.get("deleted"):
                entries.append(item)
        page_token = result.get("nextPageToken")
        if not page_token:
            break
    return entries


def list_calendar_events(
    chat_id: int | str | None = None,
    *,
    all_calendars: bool | None = None,
) -> list[dict[str, Any]]:
    creds = load_google_credentials(chat_id)
    if not creds:
        return []
    service = build("calendar", "v3", credentials=creds, cache_discovery=False)
    now = datetime.now(timezone.utc)
    if all_calendars is None:
        all_calendars = chat_id is not None

    default_tz = None
    try:
        default_tz = service.settings().get(setting="timezone").execute().get("value")
    except Exception:
        pass

    events: list[dict[str, Any]] = []
    calendar_count = 0
    calendar_failures = 0
    for calendar in _calendar_entries(service, all_calendars=bool(all_calendars)):
        calendar_count += 1
        calendar_id = str(calendar.get("id") or "primary")
        calendar_tz = str(calendar.get("timeZone") or default_tz or "")
        page_token = None
        try:
            while True:
                result = service.events().list(
                    calendarId=calendar_id,
                    timeMin=(now - timedelta(minutes=30)).isoformat(),
                    timeMax=(now + timedelta(days=14)).isoformat(),
                    singleEvents=True,
                    orderBy="startTime",
                    maxResults=250,
                    pageToken=page_token,
                ).execute()
                for source_event in result.get("items", []):
                    event = dict(source_event)
                    event["_calendarId"] = calendar_id
                    event["_calendarSummary"] = str(calendar.get("summaryOverride") or calendar.get("summary") or "")
                    if calendar_tz:
                        event["_calendarTimeZone"] = calendar_tz
                    events.append(event)
                page_token = result.get("nextPageToken")
                if not page_token:
                    break
        except Exception as exc:
            calendar_failures += 1
            print(f"calendar events skipped ({calendar_id}):", repr(exc), flush=True)
            continue
    # Previously every failed calendar was silently treated as an empty schedule,
    # making a broken OAuth connection look healthy and preventing all auto joins.
    if calendar_count and calendar_failures == calendar_count:
        raise RuntimeError("Google Calendar event listing failed for all calendars")
    return events


def event_meet_url(event: dict[str, Any]) -> str:
    # A malformed hangoutLink must not mask a valid Meet link in conferenceData
    # or in the invitation description.
    candidates = [event.get("hangoutLink")]
    conference_data = event.get("conferenceData") or {}
    if isinstance(conference_data, dict):
        for entry in conference_data.get("entryPoints") or []:
            if isinstance(entry, dict):
                candidates.append(entry.get("uri"))
    candidates.extend((event.get("location"), event.get("description")))
    for candidate in candidates:
        meet_url = normalize_meet_url(str(candidate or ""))
        if meet_url:
            return meet_url
    return ""


def _event_timezone_name(event: dict[str, Any], edge: str = "start") -> str | None:
    return (
        event.get(edge, {}).get("timeZone")
        or event.get("start", {}).get("timeZone")
        or event.get("_calendarTimeZone")
    )


def _event_datetime(event: dict[str, Any], edge: str) -> datetime | None:
    value = event.get(edge, {}).get("dateTime")
    if not value:
        return None
    dt = isoparse(value)
    tz_name = _event_timezone_name(event, edge)
    tz = None
    if tz_name:
        try:
            tz = ZoneInfo(tz_name)
        except ZoneInfoNotFoundError:
            tz = None

    if dt.tzinfo is None:
        return dt.replace(tzinfo=tz or timezone.utc)
    if tz:
        return dt.astimezone(tz)
    return dt


def event_start(event: dict[str, Any]) -> datetime | None:
    return _event_datetime(event, "start")


def event_end(event: dict[str, Any]) -> datetime | None:
    return _event_datetime(event, "end")


def event_declined_by_owner(event: dict[str, Any]) -> bool:
    for attendee in event.get("attendees", []) or []:
        if attendee.get("self") and attendee.get("responseStatus") == "declined":
            return True
    return False


def find_calendar_event_for_meet(
    meet_url: str,
    chat_id: int | str | None = None,
) -> dict[str, Any] | None:
    events: list[dict[str, Any]] = []
    personal_path = None
    if chat_id is not None:
        try:
            personal_path = google_token_file(chat_id)
        except ValueError:
            personal_path = None
        if personal_path and personal_path.exists() and personal_calendar_scopes_ready(chat_id):
            events.extend(list_calendar_events(chat_id))
    # Keep the original shared bot-calendar lookup as a fallback so existing
    # manually registered meetings continue to work unchanged.
    if TOKEN_FILE.exists():
        try:
            events.extend(list_calendar_events())
        except Exception as exc:
            # A revoked legacy shared OAuth token must not erase a valid
            # personal-calendar match or prevent /now-less registration.
            print("legacy Calendar lookup unavailable:", type(exc).__name__, flush=True)
    elif chat_id is not None and calendar_connected(chat_id):
        events.extend(list_calendar_events(chat_id))

    matches = [event for event in events if event_meet_url(event) == meet_url]
    if not matches:
        return None

    now = datetime.now(timezone.utc)

    def event_rank(event: dict[str, Any]) -> tuple[int, float]:
        start = event_start(event)
        end = event_end(event)
        if not start:
            return (3, float("inf"))

        start_utc = start.astimezone(timezone.utc)
        end_utc = end.astimezone(timezone.utc) if end else start_utc + timedelta(hours=3)

        # Prefer the occurrence that is live right now, then the next upcoming one,
        # then the most recently finished occurrence. This avoids matching an older
        # recurring/reused Meet link.
        if start_utc <= now <= end_utc + timedelta(minutes=10):
            return (0, abs((now - start_utc).total_seconds()))
        if start_utc > now:
            return (1, (start_utc - now).total_seconds())
        return (2, (now - end_utc).total_seconds())

    return min(matches, key=event_rank)


def fmt_event_time(event: dict[str, Any]) -> str:
    start = event_start(event)
    end = event_end(event)
    if not start:
        return "—"
    tz_name = _event_timezone_name(event, "start")
    tz_label = f" ({tz_name})" if tz_name else ""
    if end:
        return f"{start.strftime('%Y-%m-%d %H:%M')} – {end.strftime('%H:%M')}{tz_label}"
    return f"{start.strftime('%Y-%m-%d %H:%M')}{tz_label}"


def _queue_event_id(event: dict[str, Any]) -> str:
    return str(event.get("id") or "")


def _is_queued(event_id: str) -> bool:
    return any(str(item.get("event_id") or "") == str(event_id) for item in state.get("join_queue", []))


def _queue_position(event_id: str, premium: bool) -> int:
    queue = state.get("join_queue", [])
    ordered = order_queue(queue)
    matching = [
        item for item in ordered
        if bool(item.get("premium")) == bool(premium)
    ]
    for idx, item in enumerate(matching, 1):
        if str(item.get("event_id") or "") == str(event_id):
            return idx
    return len(matching) + 1


def _pending_free_recordings(chat_id: str, exclude_event_id: str = "") -> int:
    """Count free recordings already reserved in queue or actively being processed."""
    event_ids: set[str] = set()

    for item in state.get("join_queue", []):
        if bool(item.get("premium")):
            continue
        req = item.get("req") or {}
        if str(req.get("chat_id") or "") != str(chat_id):
            continue
        event_id = str(item.get("event_id") or "")
        if event_id and event_id != exclude_event_id:
            event_ids.add(event_id)

    active_statuses = {"remote_claimed", "reserved", "joining", "waiting_for_admission", "capturing", "recording", "delivering"}
    for event_id, launched in state.get("launched_events", {}).items():
        if bool((launched or {}).get("premium")):
            continue
        if str((launched or {}).get("chat_id") or "") != str(chat_id):
            continue
        if str(event_id) == exclude_event_id:
            continue
        if str((launched or {}).get("status") or "joining") in active_statuses:
            event_ids.add(str(event_id))

    return len(event_ids)


async def _free_recording_allowed(
    chat_id: str,
    *,
    event_id: str = "",
    include_pending: bool = True,
    notify: bool = True,
) -> bool:
    entitlement = await asyncio.to_thread(free_recording_entitlement, str(chat_id))
    if entitlement.get("premium"):
        return True

    remaining = int(entitlement.get("remaining_seconds") or 0)
    # Welcome credit is a wallet of recording SECONDS, not a one-session pass.
    # No minutes have been consumed while a recorder is queued, connecting,
    # waiting for host approval or failing to enter. A stale "joining" event
    # must never block an unused 15-minute (or even 1-second) remainder.
    # Actual usage is debited idempotently only after successful video delivery
    # by record_recording(), which caps free-only debits at available balance.
    # Concurrency is controlled separately by the worker pool and join dedup.
    if remaining > 0:
        return True

    if notify:
        notification_key = f"{chat_id}:{event_id}" if event_id else ""
        notified = state.setdefault("free_limit_notified", {})
        if not notification_key or notification_key not in notified:
            await send_subscription_offer(chat_id, "free_limit_reached")
            if notification_key:
                notified[notification_key] = datetime.now(timezone.utc).isoformat()
                await save_state()
    return False


async def _paid_recording_allowed(
    chat_id: str,
    *,
    event_id: str = "",
    notify: bool = True,
) -> bool:
    """Enforce paid recording-hour quotas before dispatch or queue activation.

    Dispatch rechecks the available reservation under the allocation lock.
    This preliminary check does not deduct credit or reserve a queued request.
    """
    quota = await asyncio.to_thread(paid_recording_entitlement, str(chat_id))
    if not quota.get("premium"):
        if notify:
            await tg_text(chat_id, t(chat_id, "wallet_empty"), with_menu=True)
            await send_subscription_offer(chat_id)
        return False
    remaining = quota.get("remaining_seconds")
    if remaining is None:
        return True  # protect grandfathered unlimited legacy subscriptions
    if await reserve_recording_seconds(chat_id, True):
        return True
    if notify:
        used = int(quota.get("used_seconds") or 0)
        limit = int(quota.get("quota_seconds") or 0)
        await tg_text(chat_id, t(chat_id, "wallet_empty"), with_menu=True)
        await send_subscription_offer(chat_id)
    return False


def queue_request_expired(item: dict[str, Any], now: datetime) -> bool:
    """Fail closed for immediate requests with missing or stale timestamps."""
    event = item.get("event") or {}
    event_id = str(item.get("event_id") or event.get("id") or "")
    if event_id.startswith("manual-"):
        try:
            seconds = max(60, min(1800, int(os.environ.get("IMMEDIATE_QUEUE_MAX_WAIT_SECONDS", "300"))))
        except ValueError:
            seconds = 300
        try:
            queued = isoparse(str(item.get("queued_at") or ""))
            start = event_start(event)
            origin = min(queued, start) if start else queued
            if origin.tzinfo is None or now >= origin + timedelta(seconds=seconds):
                return True
        except (ValueError, TypeError, OverflowError):
            return True
    end = event_end(event)
    return bool(end and now >= end.astimezone(timezone.utc))


async def expire_queue_request(item: dict[str, Any], now: datetime) -> bool:
    """Call under queue_mutation_lock; never fail work that already has an owner."""
    event_id = str(item.get("event_id") or "")
    if not event_id or not _is_queued(event_id) or not queue_request_expired(item, now):
        return False
    state["join_queue"] = [q for q in state.get("join_queue", []) if str(q.get("event_id") or "") != event_id]
    owner = state.get("launched_events", {}).get(event_id)
    if not owner and event_id not in state.get("completed_deliveries", {}) and event_id not in state.get("pending_deliveries", {}):
        chat_id = str((item.get("req") or {}).get("chat_id") or "")
        state.setdefault("failed_recordings", {}).setdefault(event_id, {
            "chat_id": chat_id, "meeting_link": item.get("meet_url"),
            "failed_at": now.isoformat(), "reason": "queue_expired",
        })
        await save_state()
        # The failure notification loop retries after a Telegram outage.
        await activity(chat_id, "expired", "queue_expired", item.get("meet_url"), event_id, f"job:{event_id}:expired")
    else:
        await save_state()
    return True


async def enqueue_meeting(
    event: dict[str, Any],
    req: dict[str, Any],
    meet_url: str,
    premium: bool,
    notify: bool = True,
) -> None:
    event_id = _queue_event_id(event) or f"queued-{uuid.uuid4()}"
    if _is_queued(event_id):
        return

    state.setdefault("join_queue", []).append({
        "event_id": event_id,
        "event": event,
        "req": req,
        "meet_url": meet_url,
        "premium": bool(premium),
        "queued_at": datetime.now(timezone.utc).isoformat(),
    })
    await save_state()

    await activity(req["chat_id"], "queued", meet_url=meet_url, job_id=event_id, event_key=f"job:{event_id}:queued")
    if not notify:
        return

    chat_id = str(req["chat_id"])
    position = _queue_position(event_id, premium)
    if premium:
        await tg_text(chat_id, t(chat_id, "queue_premium", position=position))
    else:
        await tg_text(chat_id, t(chat_id, "queue_free", position=position))


async def _dispatch_meeting(
    event: dict[str, Any],
    req: dict[str, Any],
    meet_url: str,
    premium: bool,
) -> tuple[bool, bool, str]:
    # All entrypoints use this per-process lock. It prevents competing /now
    # and queue dispatches from both observing a free shared Chrome slot.
    async with shared_chrome_dispatch_lock:
        event_id = str(event.get("id") or "")
        current = state.get("launched_events", {}).get(event_id)
        if current and current.get("status") not in {"failed", "failed_delivery"}:
            return True, False, str(current.get("pool") or "")
        credit = await reserve_recording_seconds(str(req["chat_id"]), premium)
        if credit == 0:
            return False, True, "wallet-reserved"
        return await _dispatch_meeting_serialized(event, req, meet_url, premium, credit)


async def reserve_recording_seconds(chat_id: str, premium: bool) -> int | None:
    """Called only under shared_chrome_dispatch_lock, including extensions."""
    quota = await asyncio.to_thread(paid_recording_entitlement if premium else free_recording_entitlement, chat_id)
    remaining = quota.get("remaining_seconds")
    if remaining is None and premium:
        return None  # grandfathered unlimited legacy plan
    reserved = 0
    active = {"remote_claimed", "reserved", "joining", "waiting_for_admission", "capturing", "recording", "delivering"}
    for eid, job in state.get("launched_events", {}).items():
        if str(job.get("chat_id")) != chat_id or job.get("status") not in active:
            continue
        if state.get("pending_deliveries", {}).get(eid, {}).get("billing_committed"):
            continue
        amount = job.get("reserved_seconds", 3600)
        reserved += max(0, int(amount or 0))
    return max(0, min(3600, int(remaining or 0) - reserved))


async def _dispatch_meeting_serialized(
    event: dict[str, Any],
    req: dict[str, Any],
    meet_url: str,
    premium: bool,
    reserved_seconds: int | None = None,
    previous_owner: dict | None = None,
) -> tuple[bool, bool, str]:
    event_id = event.get("id") or str(uuid.uuid4())
    chat_id = str(req["chat_id"])
    payload = {
        "bearerToken": "beonmeet-local",
        "url": meet_url,
        "name": BOT_DISPLAY_NAME,
        "teamId": "beonmeet-premium" if premium else "beonmeet-free",
        "timezone": "UTC",
        "userId": chat_id,
        "eventId": event_id,
        "botId": event_id,
    }

    # Premium always gets the reserved worker pool first. If it is full, Premium
    # is allowed to borrow unused capacity from the free pool. Free users can
    # never consume the reserved Premium pool.
    targets: list[tuple[str, str]] = []
    if premium:
        for idx, url in enumerate(PREMIUM_WORKER_URLS, 1):
            targets.append((f"premium-{idx}", url))
        for idx, url in enumerate(FREE_WORKER_URLS, 1):
            if url not in PREMIUM_WORKER_URLS:
                targets.append((f"free-overflow-{idx}", url))
    else:
        for idx, url in enumerate(FREE_WORKER_URLS, 1):
            targets.append((f"free-{idx}", url))

    saw_busy = False
    async with httpx.AsyncClient(timeout=30.0) as client:
        for pool_name, base_url in targets:
            if previous_owner and base_url == previous_owner["worker_url"]:
                continue
            if previous_owner and state["launched_events"].get(event_id) is not previous_owner:
                return True, False, pool_name
            with _worker_auth_dispatch_lease(base_url) as leased:
                if not leased:
                    saw_busy = True
                    continue
                if WORKER_AUTH_GUARD_ENABLED and not _recorder_auth_ready(base_url):
                    # Authentication may expire while the worker's HTTP health remains 200.
                    # Keep the request in the durable queue, rather than Guest / Ask to join.
                    saw_busy = True
                    continue
                # An HTTP 202 only means the worker accepted the job. The shared
                # Chrome session crashed in a real Trusted test while an Open
                # recording attempt was running. Until browser isolation is
                # verified, put the next job in the normal durable queue.
                if SHARED_CHROME_MAX_ACTIVE or WORKER_AUTH_GUARD_ENABLED:
                    try:
                        capacity_response = await client.get(f"{base_url}/capacity", timeout=6.0)
                        capacity_response.raise_for_status()
                        capacity_payload = capacity_response.json()
                        capacity = capacity_payload.get("data") or capacity_payload
                        currently_running = int(capacity["runningJobs"])
                        limit = 1 if WORKER_AUTH_GUARD_ENABLED else SHARED_CHROME_MAX_ACTIVE
                        if currently_running < 0 or currently_running >= limit:
                            saw_busy = True
                            continue
                    except Exception as exc:
                        # Unknown capacity is not an invitation to overload
                        # Chrome; preserve the request in the retryable queue.
                        print(f"meeting capacity check error ({pool_name}):", type(exc).__name__, flush=True)
                        saw_busy = True
                        continue
                if previous_owner and (state["launched_events"].get(event_id) is not previous_owner
                        or not retryable_prejoin(event_id, previous_owner)):
                    return True, False, pool_name
                # Persist ownership before the worker can send a fast callback.
                # An ambiguous network failure is not permission to dispatch the
                # same job to another lane; the original worker may have accepted.
                state["launched_events"][event_id] = {
                    "meet_url": meet_url, "chat_id": chat_id,
                    "launched_at": datetime.now(timezone.utc).isoformat(),
                    "status": "reserved", "premium": bool(premium),
                    "pool": pool_name, "worker_url": base_url,
                    "reassigned_from": previous_owner["worker_url"] if previous_owner else None,
                    "reserved_seconds": reserved_seconds,
                }
                await save_state()
                try:
                    response = await client.post(f"{base_url}/google/join", json=payload)
                except Exception as exc:
                    print(f"meeting dispatch error ({pool_name}):", type(exc).__name__, flush=True)
                    current = state["launched_events"].get(event_id)
                    # A socket connection that never opened cannot have accepted
                    # the job. A read/write failure is ambiguous and keeps ownership.
                    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)) and current and current.get("status") == "reserved":
                        if previous_owner:
                            state["launched_events"][event_id] = previous_owner
                        else:
                            state["launched_events"].pop(event_id, None)
                        await save_state()
                        saw_busy = True
                        continue
                    if current and current.get("status") == "reserved":
                        current["status"] = "joining"
                        current["dispatch_uncertain"] = True
                        await save_state()
                    return True, False, pool_name

                if response.status_code == 202:
                    current = state["launched_events"].get(event_id)
                    if current and current.get("status") == "reserved":
                        current["status"] = "joining"
                    await save_state()
                    return True, False, pool_name

                if response.status_code not in {400, 401, 403, 404, 409, 422, 429}:
                    # An unexpected success or gateway error can follow acceptance.
                    current = state["launched_events"].get(event_id)
                    if current and current["status"] == "reserved":
                        current.update(status="joining", dispatch_uncertain=True)
                        await save_state()
                    return True, False, pool_name
                # Definitive rejection is safe to release; never overwrite a
                # callback which already advanced this job.
                if state["launched_events"].get(event_id, {}).get("status") != "reserved":
                    return True, False, pool_name
                if previous_owner:
                    state["launched_events"][event_id] = previous_owner
                else:
                    state["launched_events"].pop(event_id, None)
                await save_state()
                if response.status_code == 409:
                    saw_busy = True
                    continue

                print(
                    "meeting dispatch rejected:",
                    pool_name,
                    response.status_code,
                    flush=True,
                )

    return False, saw_busy, ""


async def launch_meeting(
    event: dict[str, Any],
    req: dict[str, Any],
    meet_url: str,
    *,
    queue_if_busy: bool = True,
    notify_start: bool = True,
) -> bool:
    chat_id = str(req["chat_id"])
    premium = await asyncio.to_thread(is_premium, chat_id)
    event_id = _queue_event_id(event)
    if not premium and not await _free_recording_allowed(
        chat_id,
        event_id=event_id,
        include_pending=True,
        notify=True,
    ):
        return False
    if premium and not await _paid_recording_allowed(chat_id, event_id=event_id):
        return False

    launched, busy, pool_name = await _dispatch_meeting(
        event, req, meet_url, premium
    )
    if launched:
        await activity(chat_id, "joining", meet_url=meet_url, job_id=event_id, event_key=f"job:{event_id}:joining")
        if notify_start:
            if premium and pool_name.startswith("premium-"):
                await tg_text(chat_id, t(chat_id, "launch_premium", meet_url=meet_url))
            elif premium:
                await tg_text(chat_id, t(chat_id, "launch_priority", meet_url=meet_url))
            else:
                await tg_text(chat_id, t(chat_id, "launch_free", meet_url=meet_url))
        return True

    # A transient connection error is just as retryable as a full recorder.
    # Previously only HTTP 409 (busy) was queued; a network timeout or 5xx
    # silently dropped /now requests while claiming a retry would happen.
    # Keep the request durable for both cases until the worker recovers.
    if queue_if_busy:
        await enqueue_meeting(event, req, meet_url, premium, notify=True)
        return False

    if not busy and notify_start:
        await tg_text(chat_id, t(chat_id, "dispatch_retry", meet_url=meet_url))
    return False


async def join_progress_loop() -> None:
    """Send truthful progress before Google Meet is actually joined.

    Recorder acceptance is not admission. If Chrome or the pre-join UI hangs,
    the user previously heard nothing for minutes, even though their credit
    remains completely untouched. This loop reports distinct non-success
    states once per event, without inventing a lobby/admission status.
    """
    while True:
        try:
            now = datetime.now(timezone.utc)
            for event_id, launched in list(state.setdefault("launched_events", {}).items()):
                if not isinstance(launched, dict):
                    continue
                if str(launched.get("status") or "") != "joining":
                    continue
                chat_id = str(launched.get("chat_id") or "")
                started_raw = str(launched.get("launched_at") or "")
                if not chat_id or not started_raw:
                    continue
                try:
                    started = isoparse(started_raw)
                    age_seconds = (now - started).total_seconds()
                except Exception:
                    continue
                if age_seconds < 0:
                    continue
                # Only a confirmed lobby callback may issue admission guidance.
                key = (
                    "join_slow_notified_at" if age_seconds >= 90 else
                    "join_connecting_notified_at" if age_seconds >= 12 else ""
                )
                if not key or launched.get(key):
                    continue
                # A deploy or restart may load old "joining" events. A notice
                # designed for minute three must not be emitted twenty minutes
                # later as if this were a new attempt.
                if age_seconds > 360:
                    continue
                message_key = {
                    "join_connecting_notified_at": "join_connecting",
                    "join_slow_notified_at": "join_still_unconfirmed",
                }[key]
                await activity(chat_id, "join_progress", message_key, launched.get("meet_url"), event_id, f"job:{event_id}:{message_key}")
                await tg_text(chat_id, recording_message(t(chat_id, message_key), launched.get("meet_url"), event_id))
                # The event may be removed by a successful callback while we
                # awaited Telegram: do not resurrect it.
                current = state.setdefault("launched_events", {}).get(event_id)
                if isinstance(current, dict) and current.get("status") == "joining":
                    current[key] = datetime.now(timezone.utc).isoformat()
                    await save_state()
        except Exception as exc:
            print("join progress loop error:", type(exc).__name__, flush=True)
        await asyncio.sleep(4)


async def worker_health_loop() -> None:
    global worker_health_cache
    while True:
        urls = list(dict.fromkeys(FREE_WORKER_URLS + PREMIUM_WORKER_URLS))
        results: dict[str, bool] = {}
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                async def check(url: str) -> tuple[str, bool]:
                    try:
                        response = await client.get(f"{url}/health")
                        return url, response.status_code == 200
                    except Exception:
                        return url, False

                checks = await asyncio.gather(*(check(url) for url in urls))
                results = dict(checks)
        except Exception as exc:
            print("worker health loop error:", repr(exc), flush=True)

        if results:
            worker_health_cache = results
        await asyncio.sleep(10)


async def queue_loop() -> None:
    while True:
        globals()["queue_dispatcher_heartbeat"] = time.time()
        try:
            # A remote worker claim is a short lease. If a worker disappears before
            # acknowledging the job, put it safely back in the queue.
            now_utc = datetime.now(timezone.utc)
            expired_claims: list[str] = []
            for claim_id, claim in list(state.setdefault("remote_claims", {}).items()):
                claimed_at_raw = str(claim.get("claimed_at") or "")
                try:
                    claimed_at = isoparse(claimed_at_raw) if claimed_at_raw else now_utc
                except Exception:
                    claimed_at = now_utc
                if now_utc - claimed_at > timedelta(seconds=90):
                    item = claim.get("item") or {}
                    event_id = str(item.get("event_id") or "")
                    launched = state.get("launched_events", {}).get(event_id) or {}
                    if launched.get("status") == "remote_claimed":
                        state["launched_events"].pop(event_id, None)
                    if event_id and not _is_queued(event_id):
                        state.setdefault("join_queue", []).append(item)
                    expired_claims.append(claim_id)
            if expired_claims:
                for claim_id in expired_claims:
                    state["remote_claims"].pop(claim_id, None)
                await save_state()

            queue = state.setdefault("join_queue", [])
            if queue:
                ordered = order_queue(queue)
                for item in ordered:
                    event_id = str(item.get("event_id") or "")
                    if event_id and not _is_queued(event_id):
                        continue
                    event = item.get("event") or {}
                    req = item.get("req") or {}
                    meet_url = str(item.get("meet_url") or "")
                    premium = bool(item.get("premium"))
                    chat_id = str(req.get("chat_id") or "")

                    if not event_id or not chat_id or not meet_url:
                        state["join_queue"] = [
                            q for q in state.get("join_queue", [])
                            if str(q.get("event_id") or "") != event_id
                        ]
                        await save_state()
                        continue

                    async with queue_mutation_lock:
                        if await expire_queue_request(item, datetime.now(timezone.utc)):
                            continue

                    if ((premium and not await _paid_recording_allowed(chat_id, event_id=event_id))
                            or (not premium and not await _free_recording_allowed(
                                chat_id, event_id=event_id, include_pending=False, notify=False
                            ))):
                        state["join_queue"] = [
                            q for q in state.get("join_queue", [])
                            if str(q.get("event_id") or "") != event_id
                        ]
                        await save_state()
                        continue
                    # Serialize local queue dispatch with remote worker claims.
                    # Without this lock, a remote worker and the local pool could
                    # pick the same meeting at exactly the same moment.
                    async with queue_mutation_lock:
                        if event_id and not _is_queued(event_id):
                            continue
                        if await expire_queue_request(item, datetime.now(timezone.utc)):
                            continue
                        launched, busy, pool_name = await _dispatch_meeting(
                            event, req, meet_url, premium
                        )
                        if launched:
                            state["join_queue"] = [
                                q for q in state.get("join_queue", [])
                                if str(q.get("event_id") or "") != event_id
                            ]
                            await save_state()

                    if launched:
                        await activity(chat_id, "joining", meet_url=meet_url, job_id=event_id, event_key=f"job:{event_id}:joining")
                        if premium:
                            await tg_text(chat_id, t(chat_id, "premium_ready", meet_url=meet_url))
                        else:
                            await tg_text(chat_id, t(chat_id, "queue_ready", meet_url=meet_url))
                    elif not busy:
                        # Transient dispatch/network error. Keep the queue item and retry.
                        continue
        except Exception as exc:
            print("queue loop error:", repr(exc), flush=True)
        await asyncio.sleep(3)


def retryable_prejoin(eid: str, job: dict) -> bool:
    # Called only after two idle observations plus exact source recovery.
    if (job.get("status") != "joining" or job.get("dispatch_uncertain") or job.get("reassigned_from")
            or job.get("recording_started_at") or job.get("capture_initializing_at")
            or job.get("waiting_since") or not job.get("idle_observed_at")
            or job.get("failure_signal") not in {"navigation_failure", "browser_failure", "authentication_required"}
            or eid in state["pending_deliveries"] or eid in state["completed_deliveries"]
            or not job.get("worker_url") or not eid.startswith("manual-")):
        return False
    # The uploader creates its folder before Meet navigation. Require either
    # no folder or an exact, real, completely empty per-job folder.
    component = lambda value: re.sub(r"[^a-zA-Z0-9_-]", "_", str(value))
    folder = RECORDING_ROOT / component(job["chat_id"]) / component(eid)
    try:
        if folder.resolve() != folder:
            return False
        folder.lstat()
        return folder.is_dir() and next(folder.iterdir(), None) is None
    except FileNotFoundError:
        return True
    except (OSError, RuntimeError):
        return False


async def reconcile_recordings_loop() -> None:
    """Detect a vanished worker job without interrupting any live browser."""
    while True:
        try:
            now = datetime.now(timezone.utc)
            async with httpx.AsyncClient(timeout=5.0) as client:
                for eid, job in list(state["launched_events"].items()):
                    if job.get("status") not in {"reserved", "joining", "waiting_for_admission", "capturing", "recording"}:
                        continue
                    if eid in state["pending_deliveries"] or eid in state["completed_deliveries"]:
                        continue
                    url = str(job.get("worker_url") or "")
                    if not url:
                        # Pre-upgrade local jobs carry the exact named lane.
                        # Resolve only an unambiguous index in the configured
                        # local pool; never infer remote or shared ownership.
                        pool = str(job.get("pool") or "")
                        match = re.fullmatch(r"(premium|free)-(\d+)", pool)
                        if match:
                            endpoints = PREMIUM_WORKER_URLS if match[1] == "premium" else FREE_WORKER_URLS
                            index = int(match[2]) - 1
                            if 0 <= index < len(endpoints):
                                url = endpoints[index]
                    if url not in {*FREE_WORKER_URLS, *PREMIUM_WORKER_URLS}:
                        continue  # do not guess the identity of a legacy/remote worker
                    try:
                        age = (now - isoparse(str(job.get("launched_at") or ""))).total_seconds()
                    except (TypeError, ValueError):
                        continue
                    if age < (15 if job.get("failure_signal") else 90):
                        continue
                    try:
                        response = await client.get(f"{url}/capacity")
                        response.raise_for_status()
                        capacity = response.json()
                        capacity = capacity.get("data") or capacity
                        if int(capacity["runningJobs"]) != 0:
                            job.pop("idle_observed_at", None)
                            continue
                    except Exception:
                        continue  # unknown/offline is not proof that capture ended
                    if eid in state["pending_deliveries"] or state["launched_events"].get(eid) is not job:
                        continue
                    if not job.get("idle_observed_at"):
                        job["idle_observed_at"] = now.isoformat()
                        await save_state()
                        continue
                    if (now - isoparse(job["idle_observed_at"])).total_seconds() < (15 if job.get("failure_signal") else 60):
                        continue
                    if job.get("worker_url"):
                        recovered = await recover_exact_worker_source(eid, job)
                        if recovered is not False:
                            continue
                    if (eid in state["pending_deliveries"] or eid in state["completed_deliveries"]
                            or state["launched_events"].get(eid) is not job):
                        continue
                    reason = job.get("failure_signal") or ("capture_failure" if job["status"] == "capturing" else "worker_idle_without_handoff")
                    if age < 240 and retryable_prejoin(eid, job):
                        async with shared_chrome_dispatch_lock:
                            if state["launched_events"].get(eid) is not job or not retryable_prejoin(eid, job):
                                continue
                            accepted, _, _ = await _dispatch_meeting_serialized(
                                {"id": eid}, {"chat_id": job["chat_id"]}, job["meet_url"],
                                bool(job.get("premium")), job.get("reserved_seconds"), previous_owner=job)
                            if accepted:
                                old = lane_history(job)
                                old.update(last_failure=reason, failures=old.get("failures", 0) + 1)
                                await save_state()
                                continue
                        if state["launched_events"].get(eid) is not job or not retryable_prejoin(eid, job):
                            continue
                    history = lane_history(job)
                    history.update(last_failure=reason, failures=history.get("failures", 0) + 1)
                    job["status"] = "failed"
                    failure = {"chat_id": job["chat_id"], "meeting_link": job["meet_url"],
                               "failed_at": now.isoformat(), "reason": reason}
                    state["failed_recordings"][eid] = failure
                    await save_state()
                    await activity(job["chat_id"], "failed", reason, job["meet_url"], eid, f"job:{eid}:failed")
                    print(f"recording terminal failure job={eid} reason={reason}", flush=True)
            for eid, failure in list(state["failed_recordings"].items()):
                if failure.get("notified") or eid in state["pending_deliveries"] or eid in state["completed_deliveries"]:
                    continue
                if int(failure.get("notify_attempts") or 0) >= PENDING_DELIVERY_MAX_ATTEMPTS:
                    continue
                failure["notify_attempts"] = int(failure.get("notify_attempts") or 0) + 1
                try:
                    chat_id = failure["chat_id"]
                    message = t(chat_id, "recording_failed")
                    if failure.get("reason") in RECORDER_FAILURES:
                        explanation = RECORDER_FAILURES[failure["reason"]][{"fa": 0, "de": 2}.get(user_language(chat_id), 1)]
                        message = explanation + "\n" + message
                    if failure.get("reason") == "queue_expired":
                        message = {
                            "fa": "⌛ ضبط در زمان مجاز شروع نشد. درخواست از صف خارج شد؛ برای تلاش مجدد لینک جلسه را دوباره بفرستید.",
                            "en": "⌛ Recording could not start within the allowed waiting time. The request expired; submit the meeting link again to retry.",
                            "de": "⌛ Die Aufnahme konnte nicht innerhalb der Wartezeit starten. Die Anfrage ist abgelaufen. Sende den Meeting-Link erneut, um es noch einmal zu versuchen.",
                        }.get(user_language(chat_id), message)
                    await asyncio.wait_for(tg_text(chat_id, recording_message(message, failure.get("meeting_link"), eid)), timeout=20)
                    failure["notified"] = True
                except Exception as exc:
                    print(f"recording failure notice job={eid} error={type(exc).__name__}", flush=True)
                await save_state()
        except Exception as exc:
            print("recording reconciliation error:", type(exc).__name__, flush=True)
        await asyncio.sleep(30)


async def recover_exact_worker_source(event_id: str, job: dict[str, Any]) -> bool | None:
    """Recover only the new per-job folder, never an arbitrary legacy file."""
    chat_id = str(job.get("chat_id") or "")
    if not chat_id or not event_id or not job.get("worker_url"):
        return False
    def component(value: str) -> str:
        return re.sub(r"[^a-zA-Z0-9_-]", "_", value)
    expected = RECORDING_ROOT / component(chat_id) / component(event_id)
    try:
        folder = expected.resolve()
        if folder != expected or not folder.is_relative_to(RECORDING_ROOT) or not folder.is_dir():
            return False
        files = [p for p in folder.iterdir() if not p.is_symlink() and p.is_file()
                 and p.suffix.lower() in {".webm", ".mp4", ".mkv"} and p.stat().st_size > 0]
        if len(files) != 1:
            return False  # no cross-session guesses; report the failed job instead
        source = files[0].resolve()
        source_size = source.stat().st_size
        result = await accept_recording({"botId": event_id, "userId": chat_id,
                                         "meetingLink": job.get("meet_url"), "size": source_size}, source)
        if result.get("ok"):
            pending = state.get("pending_deliveries", {}).get(event_id)
            if pending is not None:
                pending["recovered_source_path"] = str(source)
                pending["recovered_source_size"] = source_size
                await save_state()
            print(f"recovered exact worker source job={event_id}", flush=True)
            return True
    except Exception as exc:
        attempts = int(job.get("source_recovery_attempts") or 0) + 1
        job["source_recovery_attempts"] = attempts
        job["source_recovery_error"] = type(exc).__name__
        await save_state()
        if attempts in (1, PENDING_DELIVERY_MAX_ATTEMPTS):
            print(f"worker source recovery delayed job={event_id}: {type(exc).__name__}", flush=True)
        # An inaccessible source can exist. Leave it recoverable and continue
        # scanning other jobs instead of reporting an irreversible failure.
        return None
    return False


async def state_cleanup_loop() -> None:
    while True:
        try:
            now = datetime.now(timezone.utc)
            changed = False

            # Telegram request mappings are only needed for nearby meetings and
            # recording metadata. Keeping 30 days is generous and prevents
            # unbounded controller-state growth as the user base grows.
            requests = state.setdefault("requests", {})
            for meet_url, req in list(requests.items()):
                raw = str((req or {}).get("requested_at") or "")
                try:
                    created = isoparse(raw) if raw else now
                except Exception:
                    created = now
                if now - created > timedelta(days=30):
                    requests.pop(meet_url, None)
                    changed = True

            downloads = state.setdefault("recording_downloads", {})
            for token, item in list(downloads.items()):
                expires_raw = str((item or {}).get("expires_at") or "")
                try:
                    expires_at = isoparse(expires_raw) if expires_raw else now
                except Exception:
                    expires_at = now
                if now >= expires_at:
                    file_path = Path(str((item or {}).get("file_path") or ""))
                    try:
                        file_path.relative_to(DOWNLOAD_ROOT)
                        file_path.unlink(missing_ok=True)
                    except Exception:
                        pass
                    downloads.pop(token, None)
                    changed = True

            # A missing upload source is acknowledged as a duplicate only when
            # an earlier successful delivery receipt exists. Retain receipts for
            # two days to cover upstream retry windows without unbounded state.
            completed = state.setdefault("completed_deliveries", {})
            for key, receipt in list(completed.items()):
                try:
                    finished = isoparse(str((receipt or {}).get("completed_at") or ""))
                except Exception:
                    finished = now - timedelta(days=3)
                if now - finished > timedelta(days=7):
                    completed.pop(key, None)
                    changed = True

            # Accepted jobs can fail in the external recorder before any
            # recording callback. The controller must not keep them "joining"
            # indefinitely and silently block later Calendar attempts.
            expired_unconfirmed_chats: list[str] = []
            launched_events = state.setdefault("launched_events", {})
            for event_id, launched in list(launched_events.items()):
                status = str((launched or {}).get("status") or "joining")
                raw = str(
                    (launched or {}).get("recording_started_at")
                    or (launched or {}).get("waiting_since")
                    or (launched or {}).get("launched_at")
                    or ""
                )
                try:
                    created = isoparse(raw) if raw else now
                except Exception:
                    created = now
                # Retry and admission can legitimately take several minutes;
                # only abandon unacknowledged attempts after a safe margin.
                # Never shorten the retention of an active recording to the
                # joining timeout. Completed deliveries clean themselves up.
                max_age = {
                    "joining": timedelta(minutes=20),
                    "reserved": timedelta(minutes=20),
                    "remote_claimed": timedelta(minutes=20),
                    "waiting_for_admission": timedelta(minutes=40),
                    "recording": timedelta(hours=6),
                    "capturing": timedelta(hours=6),
                    "delivering": timedelta(hours=6),
                }.get(status, timedelta(days=2))
                if now - created > max_age:
                    if status in {"recording", "capturing", "reserved"}:
                        if event_id not in state.get("pending_deliveries", {}):
                            state["failed_recordings"].setdefault(event_id, {
                                "chat_id": launched.get("chat_id"), "meeting_link": launched.get("meet_url"),
                                "failed_at": now.isoformat(), "reason": "recording_lifecycle_expired",
                            })
                            launched["status"] = "failed"
                            await activity(launched.get("chat_id"), "failed", "recording_lifecycle_expired", launched.get("meet_url"), event_id, f"job:{event_id}:failed")
                            changed = True
                        continue
                    launched_events.pop(event_id, None)
                    changed = True
                    if status in {"joining", "remote_claimed", "waiting_for_admission"} and not launched.get("recording_started_at"):
                        await activity(launched.get("chat_id"), "expired", meet_url=launched.get("meet_url"), job_id=event_id, event_key=f"job:{event_id}:expired")
                    # Only unconfirmed, never-recorded joins need a terminal
                    # user notice. Preserve legitimate recording/delivery
                    # lifecycles and do not modify the credit ledger.
                    if (
                        status in {"joining", "remote_claimed", "waiting_for_admission"}
                        and not (launched or {}).get("recording_started_at")
                        and now - created <= max_age + timedelta(minutes=15)
                    ):
                        chat_id = str((launched or {}).get("chat_id") or "")
                        if chat_id:
                            expired_unconfirmed_chats.append(chat_id)

            for chat_key, pending in list(state.setdefault("pending_meet_choices", {}).items()):
                if pending.get("expires", 0) <= time.time():
                    state["pending_meet_choices"].pop(chat_key, None)
                    changed = True

            free_limit_notified = state.setdefault("free_limit_notified", {})
            for key, raw in list(free_limit_notified.items()):
                try:
                    created = isoparse(str(raw)) if raw else now
                except Exception:
                    created = now
                if now - created > timedelta(days=2):
                    free_limit_notified.pop(key, None)
                    changed = True

            auto_registered = state.setdefault("auto_registered_events", {})
            for key, raw in list(auto_registered.items()):
                try:
                    created = isoparse(str(raw)) if raw else now
                except Exception:
                    created = now
                if now - created > timedelta(days=30):
                    auto_registered.pop(key, None)
                    changed = True

            oauth_states = state.setdefault("oauth_states", {})
            for key, item in list(oauth_states.items()):
                raw = str((item or {}).get("created_at") or "")
                try:
                    created = isoparse(raw) if raw else now
                except Exception:
                    created = now
                if now - created > timedelta(hours=1):
                    oauth_states.pop(key, None)
                    changed = True

            if changed:
                await save_state()
            # Persist removal before sending: a failed Telegram request must
            # never restore a stale join, reserve fresh free credit or send
            # duplicate notifications on the next cleanup cycle.
            for chat_id in expired_unconfirmed_chats:
                try:
                    await tg_text(chat_id, t(chat_id, "join_expired_without_recording"))
                except Exception as notify_error:
                    print(
                        "expired join notification error:",
                        type(notify_error).__name__,
                        flush=True,
                    )
        except Exception as exc:
            print("state cleanup loop error:", repr(exc), flush=True)

        await asyncio.sleep(600)


async def manual_join_blocker(chat_id: int | str, meet_url: str) -> str | None:
    """Release a failed pre-join attempt only when its assigned lane is idle."""
    target = str(chat_id)
    async with shared_chrome_dispatch_lock:
        for item in state.get("join_queue", []):
            if str((item.get("req") or {}).get("chat_id")) == target and item.get("meet_url") == meet_url:
                return "join_already_queued"

        for event_id, job in list(state.get("launched_events", {}).items()):
            if not isinstance(job, dict) or str(job.get("chat_id")) != target or job.get("meet_url") != meet_url:
                continue
            status = job.get("status")
            if status in {"capturing", "recording", "delivering"}:
                return "join_capture_in_progress"
            if status not in {"reserved", "joining", "waiting_for_admission", "remote_claimed"}:
                continue
            if status == "reserved" or job.get("recording_started_at"):
                return "join_already_processing"

            if job.get("dispatch_uncertain"):
                try:
                    if datetime.now(timezone.utc) - isoparse(job["launched_at"]) < timedelta(seconds=30):
                        return "join_already_processing"
                except (KeyError, TypeError, ValueError):
                    return "join_already_processing"

            url = job.get("worker_url")
            if not url:
                match = re.fullmatch(r"(premium|free)-(\d+)", str(job.get("pool") or ""))
                if match:
                    endpoints = PREMIUM_WORKER_URLS if match[1] == "premium" else FREE_WORKER_URLS
                    index = int(match[2]) - 1
                    if 0 <= index < len(endpoints):
                        url = endpoints[index]
            if url not in {*FREE_WORKER_URLS, *PREMIUM_WORKER_URLS}:
                return "join_already_processing"
            try:
                async with httpx.AsyncClient(timeout=3.0) as client:
                    response = await client.get(f"{url}/capacity")
                    response.raise_for_status()
                    payload = response.json()
                    idle = (payload.get("data") or payload)["runningJobs"] == 0
            except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
                idle = False

            if state["launched_events"].get(event_id) is not job or job.get("status") == "failed":
                continue
            if job.get("status") in {"capturing", "recording", "delivering"} or job.get("recording_started_at"):
                return "join_capture_in_progress"
            if not idle:
                return "waiting_admission" if job.get("status") == "waiting_for_admission" else "join_already_processing"
            if event_id in state.get("pending_deliveries", {}) or event_id in state.get("completed_deliveries", {}):
                return "join_capture_in_progress"

            job["status"] = "failed"
            state.setdefault("failed_recordings", {}).setdefault(event_id, {
                "chat_id": target, "meeting_link": meet_url,
                "failed_at": datetime.now(timezone.utc).isoformat(),
                "reason": "worker_idle_before_manual_retry", "notified": True,
            })
            await save_state()
            await activity(target, "failed", "worker_idle_before_manual_retry", meet_url, event_id, f"job:{event_id}:failed")
    return None


def same_meeting_inflight(
    chat_id: int | str,
    meet_url: str,
    event_id: str,
    now: datetime,
) -> bool:
    target_chat = str(chat_id)
    for item in state.get("join_queue", []):
        if str(item.get("event_id") or "") == event_id:
            continue
        req = item.get("req") or {}
        if (
            str(req.get("chat_id") or "") == target_chat
            and str(item.get("meet_url") or "") == meet_url
        ):
            return True

    for other_event_id, launched in state.get("launched_events", {}).items():
        if str(other_event_id) == event_id:
            continue
        if (
            str(launched.get("chat_id") or "") != target_chat
            or str(launched.get("meet_url") or "") != meet_url
        ):
            continue
        status = str(launched.get("status") or "joining")
        if status in {"recording", "waiting_for_admission", "delivering", "remote_claimed"}:
            return True
        launched_at_raw = str(launched.get("launched_at") or "")
        try:
            launched_at = isoparse(launched_at_raw) if launched_at_raw else None
        except Exception:
            launched_at = None
        if launched_at and now - launched_at < timedelta(minutes=7):
            return True
    return False


async def maybe_launch_calendar_event(
    event: dict[str, Any],
    req: dict[str, Any],
    meet_url: str,
    now: datetime,
) -> bool:
    event_id = str(event.get("id") or "")
    if not event_id or _is_queued(event_id):
        return False
    if same_meeting_inflight(req.get("chat_id") or "", meet_url, event_id, now):
        return False

    launched = state["launched_events"].get(event_id)
    if launched:
        status = str(launched.get("status") or "joining")
        launched_at_raw = launched.get("launched_at")
        launched_at = isoparse(launched_at_raw) if launched_at_raw else None
        if status in {"recording", "waiting_for_admission", "delivering"}:
            return False
        if launched_at and now - launched_at < timedelta(minutes=7):
            return False
        state["launched_events"].pop(event_id, None)
        await save_state()

    start = event_start(event)
    end = event_end(event)
    if not start:
        return False
    if end and now > end:
        return False
    live_until = (end + timedelta(minutes=5)) if end else (start + timedelta(hours=3))
    if not (start <= now <= live_until):
        return False

    await launch_meeting(event, req, meet_url)
    return True


async def calendar_loop() -> None:
    while True:
        try:
            now = datetime.now(timezone.utc)

            # Legacy/manual mode is best effort. A stale/revoked token was
            # aborting this entire loop *before* the healthy personal Premium
            # calendars were scanned, so /auto never dispatched any joins.
            if TOKEN_FILE.exists():
                legacy_error = calendar_scan_status.setdefault("__legacy_error", {})
                try:
                    legacy_events = await asyncio.to_thread(list_calendar_events)
                except Exception as exc:
                    # Avoid spamming logs with an invalid_grant every 30 seconds.
                    reason = type(exc).__name__
                    if legacy_error.get("reason") != reason:
                        print(
                            "legacy shared Calendar unavailable; personal auto continues:",
                            reason,
                            flush=True,
                        )
                    legacy_error["reason"] = reason
                    legacy_events = []
                else:
                    calendar_scan_status.pop("__legacy_error", None)
                for event in legacy_events:
                    meet_url = event_meet_url(event)
                    if not meet_url:
                        continue
                    req = state["requests"].get(meet_url)
                    if not req:
                        continue
                    await maybe_launch_calendar_event(event, req, meet_url, now)

            # Personal auto mode: once enabled, every Google Meet on that user's
            # connected calendar is discovered and launched without sending links.
            auto_settings = dict(state.setdefault("auto_join_all", {})) if AUTO_ALL_MEETINGS_ENABLED else {}
            for chat_id, enabled in auto_settings.items():
                if not enabled:
                    calendar_scan_status[chat_id] = {"status": "disabled"}
                    continue
                if not calendar_connected(chat_id):
                    calendar_scan_status[chat_id] = {"status": "reconnect"}
                    continue
                if not await asyncio.to_thread(is_premium, str(chat_id)):
                    calendar_scan_status[chat_id] = {"status": "premium required"}
                    continue
                try:
                    events = await asyncio.to_thread(list_calendar_events, chat_id)
                except Exception as exc:
                    calendar_scan_status[chat_id] = {
                        "status": "error",
                        "checked_at": datetime.now(timezone.utc).isoformat(),
                    }
                    print(f"calendar auto lookup error ({chat_id}):", repr(exc), flush=True)
                    continue

                calendar_scan_status[chat_id] = {
                    "status": "ok",
                    "checked_at": datetime.now(timezone.utc).isoformat(),
                    "events": len(events),
                    "meetings": sum(1 for event in events if event_meet_url(event)),
                }
                for source_event in events:
                    if source_event.get("status") == "cancelled" or event_declined_by_owner(source_event):
                        continue
                    meet_url = event_meet_url(source_event)
                    original_event_id = str(source_event.get("id") or "")
                    if not meet_url or not original_event_id:
                        continue

                    start = event_start(source_event)
                    end = event_end(source_event)
                    if not start:
                        continue
                    live_until = (end + timedelta(minutes=5)) if end else (start + timedelta(hours=3))
                    if not (start <= now <= live_until):
                        continue

                    calendar_id = str(source_event.get("_calendarId") or "primary")
                    stable_event_key = str(
                        uuid.uuid5(
                            uuid.NAMESPACE_URL,
                            f"beonmeet:{chat_id}:{calendar_id}:{original_event_id}",
                        )
                    )
                    event = dict(source_event)
                    event["google_event_id"] = original_event_id
                    event["google_calendar_id"] = calendar_id
                    event["id"] = f"auto-{stable_event_key}"
                    req = {
                        "chat_id": str(chat_id),
                        "requester_id": str(chat_id),
                        "ui_language": user_language(chat_id),
                        "requested_at": now.isoformat(),
                        "auto_calendar": True,
                    }

                    registered = state.setdefault("auto_registered_events", {})
                    if event["id"] not in registered:
                        await asyncio.to_thread(record_request, str(chat_id), meet_url, "auto_calendar")
                        registered[event["id"]] = now.isoformat()
                        await save_state()

                    await maybe_launch_calendar_event(event, req, meet_url, now)
        except Exception as exc:
            print("calendar loop error:", repr(exc), flush=True)
        await asyncio.sleep(CALENDAR_POLL_SECONDS)


def auto_calendar_status_message(chat_id: int | str) -> str:
    """Describe the effective scheduler state without exposing OAuth tokens."""
    key = str(chat_id)
    connected = calendar_connected(key)
    enabled = auto_join_enabled(key)
    scan = calendar_scan_status.get(key) or {}
    last_checked = str(scan.get("checked_at") or "not yet")
    reason = str(scan.get("status") or "awaiting first scan")
    summary = (
        f"📅 Automatic recording: {'ON' if enabled else 'OFF'}\n"
        f"Google Calendar: {'connected' if connected else 'reconnect required'}\n"
        f"Last scan (UTC): {last_checked}\n"
        f"Scan result: {reason}\n"
        f"Events found: {int(scan.get('events') or 0)}\n"
        f"Meet events found: {int(scan.get('meetings') or 0)}\n"
        "Enable: /auto on   Disable: /auto off   Check: /auto status"
    )
    if not connected or reason in {"error", "reconnect"}:
        summary += f"\nReconnect Calendar: {calendar_auth_url(key)}"
    return summary


async def activity(chat_id, kind, detail="", meet_url="", job_id="", event_key=""):
    await asyncio.to_thread(record_user_activity, str(chat_id or ""), kind, detail, meet_url, job_id, event_key)


MEET_CHOICE_TTL_SECONDS = 1800


def create_meet_choice(chat_id, meet_url):
    token = secrets.token_hex(8)
    state.setdefault("pending_meet_choices", {})[str(chat_id)] = {
        "token": token, "meet_url": meet_url, "expires": time.time() + MEET_CHOICE_TTL_SECONDS,
    }
    return token


def consume_meet_choice(chat_id, callback_data):
    parts = str(callback_data or "").split(":")
    if len(parts) != 3 or parts[0] != "meet" or parts[1] not in {"now", "calendar"}:
        return None
    choices = state.setdefault("pending_meet_choices", {})
    pending = choices.get(str(chat_id))
    if not pending or pending.get("token") != parts[2]:
        return None
    if pending.get("expires", 0) <= time.time():
        choices.pop(str(chat_id), None)
        return None
    link = normalize_meet_url(pending.get("meet_url", ""))
    choices.pop(str(chat_id), None)
    if not link:
        return None
    return parts[1], link


async def answer_meet_callback(callback, message=None):
    try:
        data = {"callback_query_id": callback["id"]}
        if message:
            data["text"] = message
        await asyncio.wait_for(telegram("answerCallbackQuery", data), timeout=5)
    except Exception as exc:
        print("meet choice callback acknowledgement:", type(exc).__name__, flush=True)


async def send_meet_choice(chat_id, meet_url):
    token = create_meet_choice(chat_id, meet_url)
    await save_state()
    await tg_text(chat_id, t(chat_id, "choose_meet_mode", meet_url=meet_url), reply_markup={
        "inline_keyboard": [
            [{"text": t(chat_id, "choose_now"), "callback_data": f"meet:now:{token}"}],
            [{"text": t(chat_id, "choose_calendar"), "callback_data": f"meet:calendar:{token}"}],
        ]
    })


async def telegram_loop() -> None:
    while True:
        try:
            offset = int(state.get("telegram_offset") or 0)
            url = f"{TELEGRAM_API_BASE}/bot{TELEGRAM_BOT_TOKEN}/getUpdates"
            async with httpx.AsyncClient(timeout=httpx.Timeout(40.0, connect=20.0)) as client:
                r = await client.post(
                    url,
                    data={
                        "timeout": 30,
                        "offset": offset,
                        "allowed_updates": json.dumps(["message", "callback_query"]),
                    },
                )
                r.raise_for_status()
                updates = r.json().get("result", [])

            for upd in updates:
                state["telegram_offset"] = upd["update_id"] + 1
                callback = upd.get("callback_query")
                selected_mode = None
                if callback:
                    msg = callback.get("message") or {}
                    chat = msg.get("chat") or {}
                    from_user = callback.get("from") or {}
                    chat_id = chat.get("id")
                    # An inline button is bound to the private chat that received it.
                    if not chat_id or chat.get("type") != "private" or str(from_user.get("id")) != str(chat_id):
                        await answer_meet_callback(callback)
                        continue
                    selected = consume_meet_choice(chat_id, callback.get("data"))
                    if not selected:
                        await answer_meet_callback(callback, t(chat_id, "choice_expired"))
                        continue
                    selected_mode, text = selected
                    state.setdefault("pending_now", {}).pop(str(chat_id), None)
                    await save_state()
                    await answer_meet_callback(callback)
                    try:
                        await asyncio.wait_for(telegram("editMessageReplyMarkup", {
                            "chat_id": str(chat_id), "message_id": msg["message_id"],
                            "reply_markup": json.dumps({"inline_keyboard": []}),
                        }), timeout=5)
                    except Exception as exc:
                        print("meet choice keyboard cleanup:", type(exc).__name__, flush=True)
                else:
                    msg = upd.get("message") or {}
                    chat = msg.get("chat") or {}
                    from_user = msg.get("from") or {}
                    chat_id = chat.get("id")
                    text = msg.get("text") or msg.get("caption") or ""
                    if not chat_id:
                        continue

                await asyncio.to_thread(
                    touch_user,
                    str(chat_id),
                    str(from_user.get("username") or chat.get("username") or ""),
                    str(from_user.get("first_name") or chat.get("first_name") or ""),
                    str(from_user.get("last_name") or chat.get("last_name") or ""),
                )

                # New Telegram users start in Persian regardless of their Telegram app
                # locale. Existing persisted selections are never overwritten.
                user_languages = state.setdefault("user_languages", {})
                if str(chat_id) not in user_languages:
                    user_languages[str(chat_id)] = DEFAULT_LANGUAGE
                    await save_state()

                mapped_action = BUTTON_ACTIONS.get(text)
                if mapped_action:
                    text = mapped_action

                command = text.strip().lower().split(maxsplit=1)[0] if text.strip() else ""
                action = {"/start": "start", "/new": "new", "/now": "now", "/support": "support",
                          "/credits": "credits", "/balance": "credits", "/plans": "credits",
                          "/premium": "credits", "/language": "language", "/setlanguage": "language",
                          "/auto": "auto"}.get(command)
                if action:
                    await activity(chat_id, action, event_key=f"tg:{upd['update_id']}:{action}")

                if text.startswith("/setlanguage"):
                    parts = text.split(maxsplit=1)
                    requested = parts[1] if len(parts) > 1 else DEFAULT_LANGUAGE
                    await set_user_language(chat_id, requested)
                    await tg_text(chat_id, t(chat_id, "language_changed"), with_menu=True)
                    continue

                if text.startswith("/language"):
                    await tg_text(
                        chat_id,
                        t(chat_id, "language_choose"),
                        reply_markup=telegram_language_keyboard(),
                    )
                    continue

                if text.strip().lower().split(maxsplit=1)[:1] == ["/support"]:
                    await tg_text(
                        chat_id,
                        t(chat_id, "support_message"),
                        reply_markup={"inline_keyboard": [[{
                            "text": i18n_menu(user_language(chat_id))["support"],
                            "url": "https://t.me/beonmeetsupport",
                        }]]},
                    )
                    continue

                if text.startswith("/new"):
                    state.setdefault("pending_now", {}).pop(str(chat_id), None)
                    state.setdefault("pending_meet_choices", {}).pop(str(chat_id), None)
                    await save_state()
                    await tg_text(chat_id, t(chat_id, "new_prompt"), with_menu=True)
                    continue

                if text.startswith("/admin"):
                    if ADMINUSER and str(chat_id) == ADMINUSER:
                        await tg_text(
                            chat_id,
                            t(chat_id, "admin_ready", url=make_admin_login_url()),
                        )
                    else:
                        await tg_text(chat_id, t(chat_id, "admin_only"))
                    continue

                if text.startswith(("/credits", "/balance", "/plans", "/premium")):
                    wallet = await asyncio.to_thread(recording_credit_info, str(chat_id))
                    remaining = max(0, int(wallet.get("remaining_seconds") or 0))
                    total_minutes=(remaining + 59) // 60
                    message = t(chat_id, "wallet_balance", hours=total_minutes // 60,
                                minutes=total_minutes % 60)
                    trial_seconds = int(wallet.get("trial_remaining_seconds") or 0)
                    if trial_seconds > 0:
                        trial_minutes = (trial_seconds + 59) // 60
                        message += "\n\n" + t(
                            chat_id, "wallet_trial_included",
                            hours=trial_minutes // 60, minutes=trial_minutes % 60,
                        )
                    info = await asyncio.to_thread(subscription_info, str(chat_id))
                    if info.get("premium") and str(info.get("plan") or "") in ("monthly","quarterly","halfyear"):
                        end = info.get("period_end") or info.get("until")
                        until = end.astimezone().strftime("%Y-%m-%d") if end else ""
                        message += "\n\n" + t(chat_id, "quota_legacy") + " " + until
                    await tg_text(chat_id, message, with_menu=True)
                    await send_subscription_offer(chat_id)
                    continue

                if text.startswith("/auto"):
                    parts = text.strip().lower().split(maxsplit=1)
                    explicit = parts[1] if len(parts) > 1 else ""

                    if not AUTO_ALL_MEETINGS_ENABLED:
                        if explicit in {"off", "0", "false", "disable"}:
                            state.setdefault("auto_join_all", {})[str(chat_id)] = False
                            await save_state()
                        await tg_text(chat_id, t(chat_id, "auto_unavailable"), with_menu=True)
                        continue

                    if explicit in {"status", "check"}:
                        await tg_text(chat_id, auto_calendar_status_message(chat_id), with_menu=True)
                        continue

                    # Turning the feature off is always allowed, even after Premium expires.
                    if explicit in {"off", "0", "false", "disable"}:
                        state.setdefault("auto_join_all", {})[str(chat_id)] = False
                        await save_state()
                        await tg_text(chat_id, t(chat_id, "auto_disabled"), with_menu=True)
                        continue

                    if not await asyncio.to_thread(is_premium, str(chat_id)):
                        await send_subscription_offer(chat_id, "auto_premium_only")
                        continue

                    if not calendar_connected(chat_id):
                        await tg_text(
                            chat_id,
                            t(chat_id, "auto_connect", url=calendar_auth_url(chat_id)),
                            with_menu=True,
                        )
                        continue

                    # /auto and the keyboard shortcut must be idempotent.
                    # A second tap previously toggled automatic recording OFF.
                    state.setdefault("auto_join_all", {})[str(chat_id)] = True
                    await save_state()
                    await tg_text(
                        chat_id,
                        t(chat_id, "auto_enabled") + "\n\n" + auto_calendar_status_message(chat_id),
                        with_menu=True,
                    )
                    continue

                if text.startswith("/start"):
                    premium_active = await asyncio.to_thread(is_premium, str(chat_id))
                    if not AUTO_ALL_MEETINGS_ENABLED:
                        auth_status = t(chat_id, "manual_mode_notice")
                    elif not premium_active:
                        auth_status = t(chat_id, "auto_premium_status")
                    elif calendar_connected(chat_id):
                        auth_status = t(chat_id, "calendar_connected")
                        auth_status += "\n" + t(
                            chat_id,
                            "auto_status_on" if auto_join_enabled(chat_id) else "auto_status_off",
                        )
                    else:
                        auth_status = t(
                            chat_id,
                            "calendar_disconnected",
                            url=calendar_auth_url(chat_id),
                        )
                    await tg_text(
                        chat_id,
                        t(
                            chat_id,
                            "start",
                            bot_email=BOT_EMAIL,
                            auth_status=auth_status,
                        ),
                        with_menu=True,
                    )
                    continue

                if text.strip().lower() == "/now":
                    if not await _free_recording_allowed(
                        str(chat_id),
                        include_pending=True,
                        notify=True,
                    ):
                        await activity(chat_id, "no_credit", event_key=f"tg:{upd['update_id']}:credit")
                        continue
                    state.setdefault("pending_now", {})[str(chat_id)] = True
                    await save_state()
                    await tg_text(chat_id, t(chat_id, "now_prompt"), with_menu=True)
                    continue

                meet_url = normalize_meet_url(text)
                force_now = text.strip().lower().startswith("/now") or bool(
                    state.setdefault("pending_now", {}).pop(str(chat_id), False) if meet_url else False
                )
                if selected_mode is not None:
                    force_now = selected_mode == "now"
                if meet_url:
                    if selected_mode:
                        await activity(chat_id, "mode_selected", selected_mode, meet_url, event_key=f"tg:{upd['update_id']}:mode")
                        await tg_text(chat_id, t(chat_id, "selected_now" if force_now else "selected_calendar"), with_menu=True)
                    else:
                        await activity(chat_id, "link_received", "now" if force_now else "", meet_url, event_key=f"tg:{upd['update_id']}:link")
                        if not force_now:
                            await send_meet_choice(chat_id, meet_url)
                            continue
                        state.setdefault("pending_meet_choices", {}).pop(str(chat_id), None)
                        await save_state()
                    blocker = await manual_join_blocker(chat_id, meet_url) if force_now else None
                    if blocker:
                        await activity(chat_id, "blocked", blocker, meet_url, event_key=f"tg:{upd['update_id']}:blocked")
                        await tg_text(chat_id, t(chat_id, blocker))
                        continue
                    if not await _free_recording_allowed(
                        str(chat_id),
                        include_pending=False,
                        notify=True,
                    ):
                        await activity(chat_id, "no_credit", meet_url=meet_url, event_key=f"tg:{upd['update_id']}:credit")
                        continue
                    state["requests"][meet_url] = {
                        "chat_id": str(chat_id),
                        "requester_id": str(from_user.get("id") or chat_id),
                        "first_name": from_user.get("first_name") or chat.get("first_name") or "",
                        "last_name": from_user.get("last_name") or chat.get("last_name") or "",
                        "username": from_user.get("username") or chat.get("username") or "",
                        "ui_language": user_language(chat_id),
                        "requested_at": datetime.now(timezone.utc).isoformat(),
                    }
                    await save_state()
                    await asyncio.to_thread(
                        record_request,
                        str(chat_id),
                        meet_url,
                        "now" if force_now else "calendar",
                    )

                    if force_now:
                        synthetic_event = {
                            "id": f"manual-{uuid.uuid4()}",
                            "start": {"dateTime": datetime.now(timezone.utc).isoformat()},
                            "end": {
                                "dateTime": (
                                    datetime.now(timezone.utc) + timedelta(hours=3)
                                ).isoformat()
                            },
                        }
                        await launch_meeting(
                            synthetic_event,
                            state["requests"][meet_url],
                            meet_url,
                        )
                        continue

                    try:
                        matched_event = await asyncio.to_thread(
                            find_calendar_event_for_meet,
                            meet_url,
                            str(chat_id),
                        )
                    except Exception as exc:
                        print(
                            "calendar lookup error after Telegram request:",
                            repr(exc),
                            flush=True,
                        )
                        await activity(chat_id, "calendar_error", meet_url=meet_url, event_key=f"tg:{upd['update_id']}:calendar_error")
                        await tg_text(chat_id, t(chat_id, "calendar_error"))
                        continue

                    if matched_event:
                        await activity(chat_id, "calendar_found", meet_url=meet_url, event_key=f"tg:{upd['update_id']}:calendar_found")
                        when = fmt_event_time(matched_event)
                        await tg_text(
                            chat_id,
                            t(
                                chat_id,
                                "event_found",
                                meet_url=meet_url,
                                when=when,
                            ),
                        )
                        now = datetime.now(timezone.utc)
                        start_at = event_start(matched_event)
                        end_at = event_end(matched_event)
                        live_until = (
                            end_at + timedelta(minutes=5)
                            if end_at
                            else (
                                start_at + timedelta(hours=3)
                                if start_at
                                else now
                            )
                        )
                        if start_at and start_at <= now <= live_until:
                            await launch_meeting(
                                matched_event,
                                state["requests"][meet_url],
                                meet_url,
                            )
                    else:
                        await activity(chat_id, "calendar_missing", meet_url=meet_url, event_key=f"tg:{upd['update_id']}:calendar_missing")
                        await tg_text(
                            chat_id,
                            t(
                                chat_id,
                                "event_missing",
                                bot_email=BOT_EMAIL,
                                meet_url=meet_url,
                            ),
                        )
                else:
                    await activity(chat_id, "unknown_input", event_key=f"tg:{upd['update_id']}:unknown")
                    await tg_text(chat_id, t(chat_id, "send_link"))
        except Exception as exc:
            print("telegram loop error:", repr(exc), flush=True)
            await asyncio.sleep(5)


async def recording_download_ttl_hours(owner_chat_id: str = "") -> int:
    if owner_chat_id and await asyncio.to_thread(is_premium, str(owner_chat_id)):
        return PREMIUM_DOWNLOAD_TTL_HOURS
    return FREE_DOWNLOAD_TTL_HOURS


async def create_recording_download(
    path: Path,
    filename: str,
    owner_chat_id: str = "",
    premium_at_recording: bool | None = None,
) -> tuple[str, int]:
    for existing_token, existing in state.get("recording_downloads", {}).items():
        if (existing.get("filename") == filename and existing.get("owner_chat_id") == str(owner_chat_id or "")
            and existing.get("source_path") == str(path) and existing.get("size_bytes") == path.stat().st_size
            and Path(existing.get("file_path") or "").is_file()):
            try:
                if isoparse(existing["expires_at"]) > datetime.now(timezone.utc):
                    return f"https://{DOMAIN}/download/{existing_token}", int(existing["ttl_hours"])
            except (KeyError, TypeError, ValueError):
                pass
    token = secrets.token_urlsafe(32)
    suffix = path.suffix.lower() if path.suffix else ".webm"
    stored_path = (DOWNLOAD_ROOT / f"{token}{suffix}").resolve()
    stored_path.relative_to(DOWNLOAD_ROOT)
    await asyncio.to_thread(persist_source, path, stored_path)
    ttl_hours = await recording_download_ttl_hours(owner_chat_id) if premium_at_recording is None else (PREMIUM_DOWNLOAD_TTL_HOURS if premium_at_recording else FREE_DOWNLOAD_TTL_HOURS)
    created_at = datetime.now(timezone.utc)
    expires_at = created_at + timedelta(hours=ttl_hours)
    state.setdefault("recording_downloads", {})[token] = {
        "file_path": str(stored_path),
        "source_path": str(path),
        "size_bytes": path.stat().st_size,
        "filename": filename,
        "owner_chat_id": str(owner_chat_id or ""),
        "created_at": created_at.isoformat(),
        "expires_at": expires_at.isoformat(),
        "ttl_hours": ttl_hours,
    }
    await save_state()
    return f"https://{DOMAIN}/download/{token}", ttl_hours


async def send_recording_to_recipients(
    recipients: list[dict[str, str]],
    path: Path,
    filename: str,
    premium_at_recording: bool | None = None,
) -> None:
    max_cloud = 49 * 1024 * 1024
    size = path.stat().st_size

    async def send_one_file(target: dict[str, str], file_path: Path, send_name: str, caption: str, mime: str) -> None:
        with file_path.open("rb") as fp:
            await telegram(
                "sendDocument",
                {"chat_id": target["chat_id"], "caption": caption},
                {"document": (send_name, fp, mime)},
            )

    if size <= max_cloud or TELEGRAM_API_BASE != "https://api.telegram.org":
        mime = "video/webm" if filename.endswith(".webm") else "video/mp4"
        for target in recipients:
            await send_one_file(target, path, filename, target["caption"], mime)
        return

    # The official Telegram Bot API caps uploaded files at 50 MB.
    # For larger recordings, avoid chat spam and provide one expiring full-file download.
    download_url, expires_hours = await create_recording_download(
        path,
        filename,
        owner_chat_id=str(recipients[0]["chat_id"]) if recipients else "",
        premium_at_recording=premium_at_recording,
    )
    for target in recipients:
        await tg_text(
            target["chat_id"],
            t(
                target["chat_id"],
                "large_video_download",
                url=download_url,
                hours=expires_hours,
            ),
        )


async def send_audio_to_recipients(
    recipients: list[dict[str, str]],
    path: Path,
    filename: str,
    premium_at_recording: bool | None = None,
) -> None:
    """Deliver meeting audio without blocking downstream transcription.

    Telegram's official Bot API rejects uploads around 50 MB. Prefer a compact
    speech-friendly MP3 that normally fits, and fall back to an expiring secure
    download for unusually long meetings or transient upload-size failures.
    """
    max_cloud = 49 * 1024 * 1024
    size = path.stat().st_size
    download_url: str | None = None
    download_hours = FREE_DOWNLOAD_TTL_HOURS

    for target in recipients:
        if size <= max_cloud or TELEGRAM_API_BASE != "https://api.telegram.org":
            try:
                with path.open("rb") as fp:
                    await telegram(
                        "sendDocument",
                        {
                            "chat_id": target["chat_id"],
                            "caption": target["caption"],
                        },
                        {"document": (filename, fp, "audio/mpeg")},
                    )
                continue
            except Exception as exc:
                # Do not let one Telegram upload failure cancel transcription.
                print(
                    f"audio Telegram upload failed for {target['chat_id']}: {exc!r}",
                    flush=True,
                )

        if download_url is None:
            download_url, download_hours = await create_recording_download(
                path,
                filename,
                owner_chat_id=str(recipients[0]["chat_id"]) if recipients else "",
                premium_at_recording=premium_at_recording,
            )
        await tg_text(
            target["chat_id"],
            t(
                target["chat_id"],
                "large_audio_download",
                url=download_url,
                hours=download_hours,
            ),
        )


def _normalize_transcript_text(value: str) -> str:
    text_value = re.sub(r"\s+", " ", (value or "").strip())
    # Normalize common Arabic code points to Persian forms without translating
    # or otherwise changing the original language of the meeting.
    return (
        text_value
        .replace("ي", "ی")
        .replace("ى", "ی")
        .replace("ك", "ک")
    )


def _audio_duration_seconds(audio_path: Path) -> float:
    try:
        probe = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=nw=1:nk=1",
                str(audio_path),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        return max(0.0, float(probe.stdout.strip() or "0"))
    except Exception:
        return 0.0


def transcribe_audio_local(audio_path: Path) -> tuple[str, str]:
    global _whisper_model
    from faster_whisper import WhisperModel

    if _whisper_model is None:
        # Turbo is a multilingual 809M parameter model, a better accuracy/speed
        # tradeoff than the small production model on a CPU-only shared VPS.
        # Keep concurrency to one, and cap CPU threads to protect live capture.
        model_name = os.environ.get("WHISPER_MODEL", "large-v3-turbo")
        _whisper_model = WhisperModel(
            model_name,
            device="cpu",
            compute_type=os.environ.get("WHISPER_COMPUTE_TYPE", "int8"),
            cpu_threads=max(1, min(int(os.environ.get("WHISPER_CPU_THREADS", "1")), os.cpu_count() or 1)),
            num_workers=1,
            download_root=str(DATA_DIR / "whisper-models"),
        )

    duration = _audio_duration_seconds(audio_path)
    chunk_seconds = max(45, int(os.environ.get("TRANSCRIPTION_CHUNK_SECONDS", "360")))
    chunks: list[tuple[float, Path, bool]] = []

    if duration <= 0 or duration <= chunk_seconds * 1.25:
        chunks.append((0.0, audio_path, False))
    else:
        start_at = 0.0
        index = 0
        while start_at < duration:
            length = min(float(chunk_seconds), duration - start_at)
            chunk_path = audio_path.with_name(
                f".{audio_path.stem}_transcribe_{index:04d}.wav"
            )
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-ss",
                    f"{start_at:.3f}",
                    "-t",
                    f"{length:.3f}",
                    "-i",
                    str(audio_path),
                    "-vn",
                    "-ac",
                    "1",
                    "-ar",
                    "16000",
                    "-c:a",
                    "pcm_s16le",
                    str(chunk_path),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            chunks.append((start_at, chunk_path, True))
            start_at += length
            index += 1

    lines: list[str] = []
    previous_text = ""
    language_stats: dict[str, list[float]] = {}

    try:
        for offset_seconds, chunk_path, _temporary in chunks:
            segments, info = _whisper_model.transcribe(
                str(chunk_path),
                task="transcribe",
                language=None,
                beam_size=4,
                best_of=2,
                patience=1.0,
                temperature=0.0,
                vad_filter=True,
                vad_parameters={
                    "min_silence_duration_ms": 250,
                    "speech_pad_ms": 350,
                    "min_speech_duration_ms": 200,
                },
                condition_on_previous_text=False,
                multilingual=True,
                language_detection_threshold=0.45,
                language_detection_segments=10,
                no_speech_threshold=0.6,
                compression_ratio_threshold=2.4,
                log_prob_threshold=-1.0,
            )

            language = str(getattr(info, "language", None) or "unknown")
            probability = float(
                getattr(info, "language_probability", 0.0) or 0.0
            )
            language_stats.setdefault(language, []).append(probability)

            for segment in segments:
                text_value = _normalize_transcript_text(segment.text or "")
                if not text_value:
                    continue
                # Whisper occasionally repeats the same sentence at a chunk
                # boundary. Suppress exact consecutive duplicates only.
                if text_value == previous_text:
                    continue
                previous_text = text_value
                absolute_start = offset_seconds + float(segment.start or 0.0)
                minutes = int(absolute_start // 60)
                seconds = int(absolute_start % 60)
                lines.append(f"[{minutes:02d}:{seconds:02d}] {text_value}")
    finally:
        for _offset, chunk_path, temporary in chunks:
            if temporary:
                chunk_path.unlink(missing_ok=True)

    detected = []
    for language, probabilities in sorted(
        language_stats.items(),
        key=lambda item: (-len(item[1]), item[0]),
    ):
        average = sum(probabilities) / max(1, len(probabilities))
        detected.append(f"{language} ({average * 100:.0f}%)")

    language_label = ", ".join(detected) if detected else "auto"
    return "\n".join(lines).strip(), language_label



def transcribe_audio_recovery_fast(audio_path: Path) -> tuple[str, str]:
    """Faster CPU fallback for Premium transcription and retained-file recovery."""
    global _whisper_recovery_model
    from faster_whisper import WhisperModel

    if _whisper_recovery_model is None:
        model_name = os.environ.get("RECOVERY_WHISPER_MODEL", "small")
        _whisper_recovery_model = WhisperModel(
            model_name,
            device="cpu",
            compute_type=os.environ.get("WHISPER_COMPUTE_TYPE", "int8"),
            cpu_threads=max(1, min(int(os.environ.get("WHISPER_CPU_THREADS", "2")), os.cpu_count() or 2)),
            num_workers=1,
            download_root=str(DATA_DIR / "whisper-models"),
        )

    duration = _audio_duration_seconds(audio_path)
    chunk_seconds = max(180, int(os.environ.get("RECOVERY_TRANSCRIPTION_CHUNK_SECONDS", "600")))
    chunks: list[tuple[float, Path, bool]] = []

    if duration <= 0 or duration <= chunk_seconds * 1.25:
        chunks.append((0.0, audio_path, False))
    else:
        start_at = 0.0
        index = 0
        while start_at < duration:
            length = min(float(chunk_seconds), duration - start_at)
            chunk_path = audio_path.with_name(
                f".{audio_path.stem}_recovery_{index:04d}.wav"
            )
            subprocess.run(
                [
                    "ffmpeg", "-y",
                    "-ss", f"{start_at:.3f}",
                    "-t", f"{length:.3f}",
                    "-i", str(audio_path),
                    "-vn", "-ac", "1", "-ar", "16000",
                    "-c:a", "pcm_s16le",
                    str(chunk_path),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            chunks.append((start_at, chunk_path, True))
            start_at += length
            index += 1

    lines: list[str] = []
    previous_text = ""
    language_stats: dict[str, list[float]] = {}
    try:
        for offset_seconds, chunk_path, _temporary in chunks:
            segments, info = _whisper_recovery_model.transcribe(
                str(chunk_path),
                task="transcribe",
                language=None,
                beam_size=1,
                best_of=1,
                patience=1.0,
                temperature=0.0,
                vad_filter=True,
                vad_parameters={
                    "min_silence_duration_ms": 300,
                    "speech_pad_ms": 300,
                    "min_speech_duration_ms": 200,
                },
                condition_on_previous_text=False,
                multilingual=True,
                language_detection_threshold=0.45,
                language_detection_segments=4,
                no_speech_threshold=0.6,
                compression_ratio_threshold=2.4,
                log_prob_threshold=-1.0,
            )
            language = str(getattr(info, "language", None) or "unknown")
            probability = float(getattr(info, "language_probability", 0.0) or 0.0)
            language_stats.setdefault(language, []).append(probability)

            for segment in segments:
                text_value = _normalize_transcript_text(segment.text or "")
                if not text_value or text_value == previous_text:
                    continue
                previous_text = text_value
                absolute_start = offset_seconds + float(segment.start or 0.0)
                minutes = int(absolute_start // 60)
                seconds = int(absolute_start % 60)
                lines.append(f"[{minutes:02d}:{seconds:02d}] {text_value}")
    finally:
        for _offset, chunk_path, temporary in chunks:
            if temporary:
                chunk_path.unlink(missing_ok=True)

    detected = []
    for language, probabilities in sorted(
        language_stats.items(),
        key=lambda item: (-len(item[1]), item[0]),
    ):
        average = sum(probabilities) / max(1, len(probabilities))
        detected.append(f"{language} ({average * 100:.0f}%)")

    return "\n".join(lines).strip(), (", ".join(detected) if detected else "auto")


def requester_summary(req: dict[str, Any], fallback_chat_id: str) -> str:
    full_name = " ".join(
        p for p in [str(req.get("first_name") or "").strip(), str(req.get("last_name") or "").strip()] if p
    ).strip()
    username = str(req.get("username") or "").strip()
    requester_id = str(req.get("requester_id") or fallback_chat_id)
    bits = []
    if full_name:
        bits.append(full_name)
    if username:
        bits.append(f"@{username}")
    if not bits:
        bits.append("کاربر تلگرام")
    return f"{' '.join(bits)}\n🆔 {requester_id}"

@app.on_event("startup")
async def startup() -> None:
    init_db()
    load_state()
    RECORDING_ROOT.mkdir(parents=True, exist_ok=True)
    asyncio.create_task(setup_telegram_profile())
    asyncio.create_task(telegram_loop())
    asyncio.create_task(calendar_loop())
    asyncio.create_task(queue_loop())
    asyncio.create_task(worker_health_loop())
    asyncio.create_task(recorder_owner_alert_loop())
    asyncio.create_task(join_progress_loop())
    asyncio.create_task(state_cleanup_loop())
    asyncio.create_task(delivery_recovery_loop())
    asyncio.create_task(reconcile_recordings_loop())
    asyncio.create_task(premium_upgrade_backfill_loop())
    asyncio.create_task(autoscale_loop())


@app.get("/api/billing/payment-intent")
async def billing_payment_intent(intent: str) -> dict[str, Any]:
    row = await asyncio.to_thread(get_payment_intent, intent)
    if not row:
        raise HTTPException(status_code=404, detail="Payment intent not found")
    plan = PLANS.get(str(row.get("plan_code") or ""))
    if not plan:
        raise HTTPException(status_code=409, detail="Unknown plan")
    if (
        row.get("status") == "pending"
        and str(row.get("plan_code") or "") in PUBLIC_PLAN_CODES
        and not (await asyncio.to_thread(
            paid_sales_capacity,
            str(row.get("plan_code") or ""),
            str(row.get("telegram_id") or ""),
        )).get("allowed")
    ):
        raise HTTPException(status_code=409, detail="Recorder capacity sold out; checkout temporarily paused")
    return {
        "ok": True,
        "intent": intent,
        "status": row.get("status"),
        "plan": row.get("plan_code"),
        "amount_toman": int(row.get("amount_toman") or 0),
        "label": f"شارژ {int(plan['quota_minutes']) // 60} ساعت ضبط BeOnMeet",
    }


@app.get("/api/billing/payment-return", response_class=HTMLResponse)
async def billing_payment_return(payment: str = "", receipt: str = "", intent: str = "") -> str:
    row = await asyncio.to_thread(get_payment_intent, intent)
    if not row:
        return message_page("وضعیت پرداخت", "پرداخت پیدا نشد.")

    if payment != "success" or not receipt:
        return message_page("وضعیت پرداخت", "پرداخت انجام نشد یا لغو شد. می‌تونی برگردی تلگرام و دوباره امتحان کنی.")

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.get(PAYMENT_STATUS_URL, params={"receipt": receipt})
        response.raise_for_status()
        status = response.json()
    except Exception:
        return message_page("وضعیت پرداخت", "پرداخت انجام شده ولی تأیید نهایی فعلاً در دسترس نیست. چند دقیقه دیگه دوباره وضعیت پلن رو چک کن.")

    expected_plan = str(row.get("plan_code") or "")
    expected_amount = int(row.get("amount_toman") or 0)
    if (
        not status.get("ok")
        or status.get("status") != "paid"
        or status.get("intent") != intent
        or status.get("plan") != expected_plan
        or int(status.get("amount_toman") or 0) != expected_amount
    ):
        return message_page("وضعیت پرداخت", "تأیید پرداخت کامل نشد. اگه مبلغ کم شده، رسید محفوظ می‌مونه و می‌تونیم پیگیریش کنیم.")

    already_paid = row.get("status") == "paid"
    paid_row = await asyncio.to_thread(mark_payment_paid, intent, receipt)
    telegram_id = str((paid_row or row).get("telegram_id") or "")
    purchased_seconds = int(PUBLIC_PLANS[expected_plan]["quota_minutes"]) * 60
    # An independently verified Zibal receipt is credited once. Callback retries
    # do not top up twice. Previously credited subscription receipts are
    # recognized and preserved by credit_purchase.
    wallet = await asyncio.to_thread(credit_purchase, telegram_id, expected_plan, receipt)
    remaining = max(0, int(wallet["remaining_seconds"]))
    if not already_paid:
        try:
            await tg_text(
                telegram_id,
                t(
                    telegram_id, "wallet_payment_confirmed",
                    hours=purchased_seconds // 3600,
                    balance_hours=((remaining + 59) // 60) // 60,
                    balance_minutes=((remaining + 59) // 60) % 60,
                ),
                with_menu=True,
            )
        except Exception as exc:
            print("credit purchase Telegram delivery failed:", type(exc).__name__, flush=True)
        if ADMINUSER and ADMINUSER != telegram_id:
            try:
                await tg_text(
                    ADMINUSER,
                    f"💳 شارژ ساعت ضبط\nکاربر: {telegram_id}\n"
                    f"ساعت: {purchased_seconds // 3600}\n"
                    f"مبلغ: {expected_amount:,} تومان\nرسید: {receipt}",
                )
            except Exception as exc:
                print("admin credit purchase notification failed:", type(exc).__name__, flush=True)
    return message_page("شارژ ساعت ضبط موفق بود", "اعتبار خریداری‌شده به موجودی قبلی اضافه شد و تاریخ انقضا ندارد. موجودی را در تلگرام از بخش شارژ ساعت ببین.")


def _remote_worker_alive(entry: dict[str, Any]) -> bool:
    try:
        last_seen = isoparse(str(entry.get("last_seen") or ""))
        return datetime.now(timezone.utc) - last_seen <= timedelta(seconds=30)
    except Exception:
        return False


@app.post("/internal/worker/heartbeat")
async def remote_worker_heartbeat(
    request: Request,
    x_beonmeet_secret: str = Header(...),
) -> dict[str, Any]:
    if x_beonmeet_secret != INTERNAL_SECRET:
        raise HTTPException(status_code=403, detail="Forbidden")
    data = await request.json()
    worker_id = str(data.get("worker_id") or "").strip()
    pool = str(data.get("pool") or "free").strip().lower()
    slots = max(1, min(32, int(data.get("slots") or 1)))
    if not worker_id or pool not in {"free", "premium"}:
        raise HTTPException(status_code=400, detail="Invalid worker")
    active_jobs = max(0, int(data.get("active_jobs") or 0))
    max_jobs = max(1, int(data.get("max_jobs") or slots))
    available_slots = max(0, int(data.get("available_slots") or (max_jobs - active_jobs)))
    account_id = str(data.get("account_id") or "primary")
    worker_state = {
        "pool": pool,
        "slots": slots,
        "active_jobs": active_jobs,
        "max_jobs": max_jobs,
        "available_slots": available_slots,
        "account_id": account_id,
        "last_seen": datetime.now(timezone.utc).isoformat(),
    }
    remote_worker_cache[worker_id] = worker_state
    try:
        STATE_STORE.redis.setex(
            f"beonmeet:worker:{worker_id}",
            60,
            json.dumps(worker_state, ensure_ascii=False, separators=(",", ":")),
        )
    except Exception as exc:
        print("remote worker heartbeat Redis error:", repr(exc), flush=True)
    return {"ok": True}


@app.post("/internal/worker/claim")
async def remote_worker_claim(
    request: Request,
    x_beonmeet_secret: str = Header(...),
) -> dict[str, Any]:
    if x_beonmeet_secret != INTERNAL_SECRET:
        raise HTTPException(status_code=403, detail="Forbidden")
    data = await request.json()
    worker_id = str(data.get("worker_id") or "").strip()
    pool = str(data.get("pool") or "free").strip().lower()
    slots = max(1, min(32, int(data.get("slots") or 1)))
    if not worker_id or pool not in {"free", "premium"}:
        raise HTTPException(status_code=400, detail="Invalid worker")

    existing_worker = remote_worker_cache.get(worker_id) or {}
    account_id = str(data.get("account_id") or existing_worker.get("account_id") or "primary")
    remote_worker_cache[worker_id] = {
        "pool": pool,
        "slots": slots,
        "active_jobs": int(existing_worker.get("active_jobs") or 0),
        "max_jobs": int(existing_worker.get("max_jobs") or slots),
        "available_slots": int(existing_worker.get("available_slots") or slots),
        "account_id": account_id,
        "last_seen": datetime.now(timezone.utc).isoformat(),
    }

    chosen: dict[str, Any] | None = None
    claim_id = ""
    async with queue_mutation_lock:
        queue = state.setdefault("join_queue", [])
        candidates = order_queue(queue)
        for item in candidates:
            premium = bool(item.get("premium"))
            # Reserved Premium workers only serve Premium. General workers may
            # take Premium overflow first, then free jobs.
            if pool == "premium" and not premium:
                continue
            event_id = str(item.get("event_id") or "")
            if not event_id or not _is_queued(event_id):
                continue
            if await expire_queue_request(item, datetime.now(timezone.utc)):
                continue
            req = item.get("req") or {}
            chat_id = str(req.get("chat_id") or "")
            if ((premium and not await _paid_recording_allowed(chat_id, event_id=event_id, notify=False))
                    or (not premium and not await _free_recording_allowed(
                        chat_id, event_id=event_id, include_pending=False, notify=False
                    ))):
                continue
            chosen = item
            state["join_queue"] = [
                q for q in state.get("join_queue", [])
                if str(q.get("event_id") or "") != event_id
            ]
            claim_id = uuid.uuid4().hex
            state.setdefault("remote_claims", {})[claim_id] = {
                "item": item,
                "worker_id": worker_id,
                "pool": pool,
                "claimed_at": datetime.now(timezone.utc).isoformat(),
            }
            req = item.get("req") or {}
            state.setdefault("launched_events", {})[event_id] = {
                "meet_url": item.get("meet_url"),
                "chat_id": str(req.get("chat_id") or ""),
                "launched_at": datetime.now(timezone.utc).isoformat(),
                "status": "remote_claimed",
                "premium": premium,
                "pool": f"remote:{worker_id}",
            }
            break

    if not chosen:
        return {"ok": True, "job": None}

    await save_state()
    req = chosen.get("req") or {}
    event_id = str(chosen.get("event_id") or "")
    premium = bool(chosen.get("premium"))
    return {
        "ok": True,
        "claim_id": claim_id,
        "job": {
            "bearerToken": "beonmeet-remote",
            "url": str(chosen.get("meet_url") or ""),
            "name": BOT_DISPLAY_NAME,
            "teamId": "beonmeet-premium" if premium else "beonmeet-free",
            "timezone": "UTC",
            "userId": str(req.get("chat_id") or ""),
            "eventId": event_id,
            "botId": event_id,
        },
    }


@app.post("/internal/worker/accepted")
async def remote_worker_accepted(
    request: Request,
    x_beonmeet_secret: str = Header(...),
) -> dict[str, Any]:
    if x_beonmeet_secret != INTERNAL_SECRET:
        raise HTTPException(status_code=403, detail="Forbidden")
    data = await request.json()
    claim_id = str(data.get("claim_id") or "").strip()
    claim = state.setdefault("remote_claims", {}).pop(claim_id, None)
    if not claim:
        return {"ok": True, "already_handled": True}

    item = claim.get("item") or {}
    event_id = str(item.get("event_id") or "")
    req = item.get("req") or {}
    chat_id = str(req.get("chat_id") or "")
    if event_id:
        launched = state.setdefault("launched_events", {}).setdefault(event_id, {})
        launched["status"] = "joining"
        launched["launched_at"] = datetime.now(timezone.utc).isoformat()
    await save_state()

    if chat_id:
        if bool(item.get("premium")):
            await tg_text(chat_id, t(chat_id, "premium_ready", meet_url=""))
        else:
            await tg_text(chat_id, t(chat_id, "queue_ready", meet_url=""))
    return {"ok": True}


@app.post("/internal/worker/requeue")
async def remote_worker_requeue(
    request: Request,
    x_beonmeet_secret: str = Header(...),
) -> dict[str, Any]:
    if x_beonmeet_secret != INTERNAL_SECRET:
        raise HTTPException(status_code=403, detail="Forbidden")
    data = await request.json()
    claim_id = str(data.get("claim_id") or "").strip()
    claim = state.setdefault("remote_claims", {}).pop(claim_id, None)
    if not claim:
        return {"ok": True, "already_handled": True}

    item = claim.get("item") or {}
    event_id = str(item.get("event_id") or "")
    if event_id:
        launched = state.setdefault("launched_events", {}).get(event_id) or {}
        if launched.get("status") in {"remote_claimed", "joining"}:
            state["launched_events"].pop(event_id, None)
        if not _is_queued(event_id):
            item["queued_at"] = datetime.now(timezone.utc).isoformat()
            state.setdefault("join_queue", []).append(item)
    await save_state()
    return {"ok": True}


@app.get("/download/{token}")
async def download_recording(token: str):
    item = state.setdefault("recording_downloads", {}).get(token)
    if not item:
        raise HTTPException(status_code=404, detail="Download not found or expired")
    expires_raw = str(item.get("expires_at") or "")
    try:
        expires_at = isoparse(expires_raw)
    except Exception:
        expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    if datetime.now(timezone.utc) >= expires_at:
        raise HTTPException(status_code=410, detail="Download expired")
    file_path = Path(str(item.get("file_path") or "")).resolve()
    try:
        file_path.relative_to(DOWNLOAD_ROOT)
    except ValueError:
        raise HTTPException(status_code=404, detail="Download not found")
    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(status_code=404, detail="Download file missing")
    filename = str(item.get("filename") or file_path.name)
    return FileResponse(
        path=str(file_path),
        filename=filename,
        media_type="application/octet-stream",
    )


async def _resolve_download_owner(token: str, item: dict[str, Any], file_path: Path) -> str:
    owner_chat_id = str(item.get("owner_chat_id") or "").strip()
    if owner_chat_id:
        return owner_chat_id

    created_raw = str(item.get("created_at") or "").strip()
    if not created_raw:
        expires_raw = str(item.get("expires_at") or "").strip()
        try:
            ttl_hours = int(item.get("ttl_hours") or FREE_DOWNLOAD_TTL_HOURS)
            created_raw = (
                isoparse(expires_raw) - timedelta(hours=ttl_hours)
            ).isoformat()
        except Exception:
            created_raw = ""
    if not created_raw:
        raise HTTPException(status_code=409, detail="Recording identity is unavailable")

    recording = await asyncio.to_thread(
        find_recording_for_artifact,
        str(item.get("filename") or file_path.name),
        int(file_path.stat().st_size),
        created_raw,
        15,
    )
    if not recording:
        raise HTTPException(status_code=409, detail="Recording owner could not be resolved safely")
    return str(recording.get("telegram_id") or "").strip()


async def _recover_premium_download_inner(token: str, chat_id: str) -> None:
    recovery = state.setdefault("premium_recoveries", {}).setdefault(token, {})
    item = state.setdefault("recording_downloads", {}).get(token) or {}
    file_path = Path(str(item.get("file_path") or "")).resolve()
    audio_path = DOWNLOAD_ROOT / f".premium-recovery-{token[:16]}.mp3"
    transcript_path = DOWNLOAD_ROOT / f".premium-recovery-{token[:16]}.txt"
    try:
        recovery["attempts"] = int(recovery.get("attempts") or 0) + 1
        recovery["status"] = "processing"
        recovery["updated_at"] = datetime.now(timezone.utc).isoformat()
        await save_state()

        if not bool(recovery.get("audio_delivered")):
            await asyncio.to_thread(
                subprocess.run,
                [
                    "ffmpeg", "-y", "-i", str(file_path),
                    "-vn", "-ac", "1", "-ar", "44100",
                    "-c:a", "libmp3lame", "-b:a", "64k", str(audio_path),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            await send_audio_to_recipients(
                [{"chat_id": chat_id, "caption": t(chat_id, "audio_ready_caption")}],
                audio_path,
                f"{Path(str(item.get('filename') or file_path.name)).stem}.mp3",
            )
            recovery["audio_delivered"] = True
            recovery["audio_delivered_at"] = datetime.now(timezone.utc).isoformat()
            recovery["updated_at"] = datetime.now(timezone.utc).isoformat()
            await save_state()

        if not bool(recovery.get("transcript_delivered")):
            if not audio_path.exists():
                await asyncio.to_thread(
                    subprocess.run,
                    [
                        "ffmpeg", "-y", "-i", str(file_path),
                        "-vn", "-ac", "1", "-ar", "44100",
                        "-c:a", "libmp3lame", "-b:a", "64k", str(audio_path),
                    ],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            await tg_text(chat_id, t(chat_id, "transcribing"))
            async with TRANSCRIPTION_SEMAPHORE:
                transcript, detected_language = await asyncio.to_thread(
                    transcribe_audio_recovery_fast,
                    audio_path,
                )
            if transcript:
                transcript_path.write_text(
                    t(chat_id, "transcript_header")
                    + "\n"
                    + t(chat_id, "transcript_warning")
                    + "\n"
                    + t(chat_id, "transcript_detected", languages=detected_language)
                    + "\n\n"
                    + transcript,
                    encoding="utf-8",
                )
                with transcript_path.open("rb") as fp:
                    await telegram(
                        "sendDocument",
                        {
                            "chat_id": chat_id,
                            "caption": t(chat_id, "transcript_ready_caption"),
                        },
                        {
                            "document": (
                                f"{Path(str(item.get('filename') or file_path.name)).stem}-transcript.txt",
                                fp,
                                "text/plain",
                            )
                        },
                    )
            else:
                await tg_text(chat_id, t(chat_id, "transcript_empty"))
            recovery["transcript_delivered"] = True
            recovery["transcript_empty"] = not bool(transcript)
            recovery["transcript_delivered_at"] = datetime.now(timezone.utc).isoformat()

        recovery["status"] = "completed"
        recovery["updated_at"] = datetime.now(timezone.utc).isoformat()
        recovery["last_error"] = ""
        await save_state()
    except Exception as exc:
        recovery["status"] = "failed"
        recovery["last_error"] = repr(exc)[:1000]
        recovery["updated_at"] = datetime.now(timezone.utc).isoformat()
        await save_state()
        print(f"premium recovery failed for {token}: {exc!r}", flush=True)
    finally:
        audio_path.unlink(missing_ok=True)
        transcript_path.unlink(missing_ok=True)
        premium_recovery_tasks.pop(token, None)


async def premium_upgrade_backfill_loop() -> None:
    """Backfill Premium outputs when a user upgrades after a recent meeting.

    Only exact download artifacts are considered, ownership must resolve safely,
    the user must be Premium now, and the recording must have occurred outside
    any Premium entitlement window. Existing Premium meetings are never resent.
    """
    await asyncio.sleep(8)
    while True:
        try:
            downloads = list(state.setdefault("recording_downloads", {}).items())
            for token, item in downloads:
                recovery = state.setdefault("premium_recoveries", {}).get(token) or {}
                recovery_status = str(recovery.get("status") or "")
                recovery_task = premium_recovery_tasks.get(token)
                if recovery_status == "completed":
                    continue
                if recovery_status in {"queued", "processing"} and recovery_task is not None and not recovery_task.done():
                    continue
                if int(recovery.get("attempts") or 0) >= 3 and recovery_status not in {"queued", "processing"}:
                    continue

                item = item or {}
                expires_raw = str(item.get("expires_at") or "")
                try:
                    expires_at = isoparse(expires_raw)
                except Exception:
                    continue
                if datetime.now(timezone.utc) >= expires_at:
                    continue

                file_path = Path(str(item.get("file_path") or "")).resolve()
                try:
                    file_path.relative_to(DOWNLOAD_ROOT)
                except ValueError:
                    continue
                if not file_path.exists() or not file_path.is_file():
                    continue

                created_raw = str(item.get("created_at") or "").strip()
                if not created_raw:
                    ttl_hours = int(item.get("ttl_hours") or FREE_DOWNLOAD_TTL_HOURS)
                    created_raw = (
                        expires_at - timedelta(hours=ttl_hours)
                    ).isoformat()
                recording = await asyncio.to_thread(
                    find_recording_for_artifact,
                    str(item.get("filename") or file_path.name),
                    int(file_path.stat().st_size),
                    created_raw,
                    15,
                )
                if not recording:
                    continue

                chat_id = str(recording.get("telegram_id") or "").strip()
                recorded_at = str(recording.get("created_at") or "").strip()
                if not chat_id or not recorded_at:
                    continue
                if not await asyncio.to_thread(is_premium, chat_id):
                    continue
                if await asyncio.to_thread(was_premium_at, chat_id, recorded_at):
                    continue

                recovery = state.setdefault("premium_recoveries", {}).setdefault(token, {})
                recovery["chat_id"] = chat_id
                recovery["status"] = "queued"
                recovery["reason"] = "upgraded_after_recording"
                recovery["updated_at"] = datetime.now(timezone.utc).isoformat()
                await save_state()
                task = premium_recovery_tasks.get(token)
                if task is None or task.done():
                    premium_recovery_tasks[token] = asyncio.create_task(
                        _recover_premium_download_inner(token, chat_id)
                    )
                print(
                    f"premium upgrade backfill queued token={token[:8]} chat_id={chat_id}",
                    flush=True,
                )
        except Exception as exc:
            print("premium upgrade backfill loop error:", repr(exc), flush=True)

        await asyncio.sleep(60)


@app.get("/recover-premium/{token}")
async def recover_premium_download(token: str) -> dict[str, Any]:
    item = state.setdefault("recording_downloads", {}).get(token)
    if not item:
        raise HTTPException(status_code=404, detail="Download not found or expired")
    expires_raw = str(item.get("expires_at") or "")
    try:
        expires_at = isoparse(expires_raw)
    except Exception:
        raise HTTPException(status_code=410, detail="Download expired")
    if datetime.now(timezone.utc) >= expires_at:
        raise HTTPException(status_code=410, detail="Download expired")

    file_path = Path(str(item.get("file_path") or "")).resolve()
    try:
        file_path.relative_to(DOWNLOAD_ROOT)
    except ValueError:
        raise HTTPException(status_code=404, detail="Download not found")
    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(status_code=404, detail="Download file missing")

    chat_id = await _resolve_download_owner(token, item, file_path)
    if not chat_id or not await asyncio.to_thread(is_premium, chat_id):
        raise HTTPException(status_code=409, detail="Premium is not active for recording owner")

    recovery = state.setdefault("premium_recoveries", {}).setdefault(token, {})
    if recovery.get("status") == "completed":
        return {
            "ok": True,
            "queued": False,
            "duplicate": True,
            "status": "completed",
            "audio_delivered": bool(recovery.get("audio_delivered")),
            "transcript_delivered": bool(recovery.get("transcript_delivered")),
        }

    recovery["chat_id"] = chat_id
    recovery["status"] = "queued"
    recovery["updated_at"] = datetime.now(timezone.utc).isoformat()
    await save_state()

    task = premium_recovery_tasks.get(token)
    if task is None or task.done():
        premium_recovery_tasks[token] = asyncio.create_task(
            _recover_premium_download_inner(token, chat_id)
        )
    return {"ok": True, "queued": True, "status": recovery.get("status")}


@app.get("/recover-premium/{token}/status")
async def recover_premium_download_status(token: str) -> dict[str, Any]:
    recovery = state.setdefault("premium_recoveries", {}).get(token)
    if not recovery:
        raise HTTPException(status_code=404, detail="Recovery not found")
    return {
        "ok": True,
        "status": recovery.get("status"),
        "audio_delivered": bool(recovery.get("audio_delivered")),
        "transcript_delivered": bool(recovery.get("transcript_delivered")),
        "transcript_empty": bool(recovery.get("transcript_empty")),
        "last_error": str(recovery.get("last_error") or ""),
        "updated_at": recovery.get("updated_at"),
    }


def queue_health_snapshot() -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    ages = []
    for item in state.get("join_queue", []):
        try:
            ages.append(max(0, int((now - isoparse(item["queued_at"])).total_seconds())))
        except (KeyError, ValueError, TypeError):
            continue
    beat = globals().get("queue_dispatcher_heartbeat")
    return {
        "oldest_queue_seconds": max(ages, default=0),
        "queue_dispatcher_heartbeat_age_seconds": max(0, int(time.time() - beat)) if beat else None,
        "queue_expired_requests": sum(job.get("reason") == "queue_expired" for job in state.get("failed_recordings", {}).values()),
    }


RECORDER_FAILURES = {
    "browser_failure": ("مرورگر ضبط از دسترس خارج شد.", "Recorder browser lost.", "Aufnahmebrowser ausgefallen."),
    "navigation_failure": ("اتصال به صفحه جلسه برقرار نشد.", "Could not reach Meet.", "Meet war nicht erreichbar."),
    "authentication_required": ("ورود حساب گوگل ضبط‌کننده لازم است.", "Recorder Google sign-in required.", "Google-Anmeldung erforderlich."),
    "access_denied": ("گوگل میت اجازه ورود نداد.", "Meet denied access.", "Meet hat den Zugriff verweigert."),
    "entry_unconfirmed": ("ورود به جلسه تأیید نشد.", "Meeting entry unconfirmed.", "Beitritt unbestätigt."),
    "admission_timeout": ("مهلت انتظار برای ورود تمام شد.", "Admission wait expired.", "Wartezeit abgelaufen."),
    "capture_failure": ("دریافت صدا و تصویر شروع نشد.", "Media capture failed to start.", "Aufnahme konnte nicht starten."),
}


def lane_history(job):
    url = (job or {}).get("worker_url")
    return state.setdefault("lane_history", {}).setdefault(url, {}) if url else {}


def recorder_auth_snapshot() -> list[dict[str, Any]]:
    now = datetime.now(timezone.utc).timestamp()
    try:
        proof = json.loads(WORKER_AUTH_STATE_FILE.read_text(encoding="utf-8")).get("workers") or {}
    except (OSError, ValueError, AttributeError):
        proof = {}
    rows = []
    for lane, url in enumerate(dict.fromkeys(FREE_WORKER_URLS + PREMIUM_WORKER_URLS), 1):
        entry = proof.get(url) or {}
        authenticated = _recorder_auth_ready(url)
        status = entry.get("status") or ("verified" if authenticated else "inconclusive")
        if status == "verified" and not authenticated:
            status = "inconclusive"
        verified_at = int(entry.get("last_verified_at") or (entry.get("checked_at") if entry.get("ready") else 0) or 0)
        history = state.get("lane_history", {}).get(url, {})
        jobs = [f"{eid[-10:]} {job.get('status')}" for eid, job in state.get("launched_events", {}).items()
                if job.get("worker_url") == url and job.get("status") in
                {"reserved", "joining", "waiting_for_admission", "recording", "capturing", "delivering"}]
        rows.append({
            "history": history, "jobs": ", ".join(jobs), "resources": entry.get("resources", {}),
            "restarts": entry.get("restarts", 0), "failures": entry.get("failures", 0),
            "lane": lane, "status": status, "reason": entry.get("reason") or "",
            "transport_healthy": worker_health_cache.get(url),
            "available": authenticated and entry.get("running_jobs") == 0 and worker_health_cache.get(url) is True,
            "running_jobs": entry.get("running_jobs"),
            "verified_age": max(0, int(now - verified_at)) if verified_at else None,
            "verdict_since": int(entry.get("verdict_since") or 0),
            "checked_at": int(entry.get("checked_at") or 0),
        })
    return rows


async def recorder_owner_alert_loop() -> None:
    while True:
        try:
            if ADMINUSER and WORKER_AUTH_GUARD_ENABLED:
                alerts = state.setdefault("recorder_owner_alerts", {})
                now = datetime.now(timezone.utc).timestamp()
                lanes = recorder_auth_snapshot()
                qh = queue_health_snapshot()
                conditions = {
                    "no_ready_lanes": not any(_recorder_auth_ready(url) for url in set(FREE_WORKER_URLS + PREMIUM_WORKER_URLS)),
                    "queue_delay": qh["oldest_queue_seconds"] >= 120,
                    "dispatcher_stale": qh["queue_dispatcher_heartbeat_age_seconds"] is None or qh["queue_dispatcher_heartbeat_age_seconds"] >= 120,
                }
                for row in lanes:
                    lane = row["lane"]
                    if row["status"] not in {"checking", "busy"}:
                        conditions[f"worker {lane} unavailable"] = (
                            row["status"] in {"unavailable", "reauthentication_required"}
                            or row["failures"] >= 2 or row["transport_healthy"] is False
                            or (row["status"] == "inconclusive" and now - row["checked_at"] > WORKER_AUTH_MAX_AGE_SECONDS))
                    conditions[f"worker {lane} repeated job failures"] = row["history"].get("failures", 0) >= 2
                for name, unhealthy in conditions.items():
                    key = "queue-alert:" + name
                    if not unhealthy:
                        if alerts.pop(key, None) is not None:
                            await save_state()
                        continue
                    if now - float(alerts.get(key) or 0) >= 900:
                        await asyncio.wait_for(tg_text(ADMINUSER, f"BeOnMeet recording alert: {name}\n" + "\n".join(
                            f"{r['lane']} {r['status']} {r['reason']} {r['history'].get('last_failure', '')}" for r in lanes)), timeout=20)
                        alerts[key] = now
                        await save_state()
                for row in lanes:
                    if row["status"] != "reauthentication_required":
                        continue
                    # Require two successful checks of the same explicit Google
                    # challenge. Stale proof and transient errors never request login.
                    if not 0 <= now - row["checked_at"] <= WORKER_AUTH_MAX_AGE_SECONDS:
                        continue
                    if row["checked_at"] - row["verdict_since"] < 60:
                        continue
                    lane = str(row["lane"])
                    if alerts.get(lane) == row["verdict_since"]:
                        continue
                    await asyncio.wait_for(tg_text(
                        ADMINUSER,
                        f"ورکر {lane} ضبط گوگل‌میت به ورود دوباره نیاز دارد. این وضعیت در دو بررسی مستقل گوگل تأیید شد.",
                    ), timeout=20)
                    alerts[lane] = row["verdict_since"]
                    await save_state()
        except Exception as exc:
            print("private recorder health alert failed:", type(exc).__name__, flush=True)
        await asyncio.sleep(60)


@app.get("/admin/recorder-health", response_class=HTMLResponse)
async def admin_recorder_health(request: Request):
    _require_admin(request)
    health_info = await health()
    lanes = recorder_auth_snapshot()
    stages = [job.get("status") for job in state["launched_events"].values()]
    running_captures = [
        int((datetime.now(timezone.utc) - isoparse(job["recording_started_at"])).total_seconds())
        for job in state["launched_events"].values()
        if job.get("status") == "recording" and job.get("recording_started_at")
        and not job.get("idle_observed_at")
    ]
    memory = {
        parts[0].rstrip(":"): int(parts[1])
        for line in Path("/proc/meminfo").read_text().splitlines()
        if (parts := line.split()) and parts[0] in {"MemTotal:", "MemAvailable:"}
    }
    disk = shutil.disk_usage(RECORDING_SPOOL)
    metrics = [
        ("ظرفیت ورکرها", len(lanes)),
        ("احراز هویت تأییدشده", health_info["authenticated_free_workers"]),
        ("ورکرهای آماده", sum(row["available"] for row in lanes)),
        ("ورکرهای مشغول", sum(bool(row["running_jobs"]) for row in lanes)),
        ("ورکرهای غیرآماده", sum(not row["available"] and not row["running_jobs"] for row in lanes)),
        ("درخواست‌های در صف", health_info["free_queue"] + health_info["premium_queue"]),
        ("قدیمی‌ترین درخواست (ثانیه)", health_info["oldest_queue_seconds"]),
        ("آخرین چرخه صف (ثانیه)", health_info["queue_dispatcher_heartbeat_age_seconds"]),
        ("درخواست‌های منقضی شده", health_info["queue_expired_requests"]),
        ("در حال اتصال", stages.count("joining") + stages.count("reserved")),
        ("منتظر پذیرش", stages.count("waiting_for_admission")),
        ("در انتظار تأیید داده ضبط", stages.count("capturing")),
        ("ضبط فعال", len(running_captures)),
        ("طول ضبط‌های فعال به ثانیه", "، ".join(str(seconds) for seconds in running_captures) or "—"),
        ("در حال پردازش یا ارسال", health_info["active_delivery_jobs"]),
        ("تحویل‌های در انتظار", health_info["pending_delivery_jobs"]),
        ("تحویل‌های تکمیل‌شده اخیر", len(state["completed_deliveries"])),
        ("ضبط‌های ناموفق", health_info["failed_recording_jobs"]),
        ("تحویل‌های ناموفق", health_info["failed_delivery_jobs"]),
        ("تلاش‌های بازیابی فایل", sum(int(job.get("source_recovery_attempts") or 0)
                                      for job in state["launched_events"].values())),
        ("میانگین بار پردازنده در یک دقیقه", f"{health_info['load_average_1m']:.2f}"),
        ("رم در دسترس", f"{memory.get('MemAvailable', 0) // 1024} MB"),
        ("فضای آزاد فایل‌های ضبط", f"{disk.free / (1024 ** 3):.1f} GB"),
    ]
    cards = "".join(f'<div class="card metric"><div class="label">{_esc(label)}</div>'
                    f'<div class="num">{_esc(value)}</div></div>' for label, value in metrics)
    rows = "".join(f"<tr><td>{row['lane']}</td><td>{_esc(row['transport_healthy'])}</td>"
                   f"<td>{_esc(row['status'])}</td><td>{_esc(row['verified_age'])}</td>"
                   f"<td>{_esc(row['reason'])}</td><td>{_esc(row['jobs'])}</td>"
                   f"<td>{_esc(row['history'].get('entry', '—'))}</td>"
                   f"<td>{_esc(row['history'].get('recorded', '—'))}</td>"
                   f"<td>{_esc(row['history'].get('delivered', '—'))}</td>"
                   f"<td>{row['history'].get('failures', 0)} / {row['failures']}</td>"
                   f"<td>{_esc(row['history'].get('last_failure', '—'))}</td>"
                   f"<td>{row['restarts']}</td><td>{_esc(str(row['resources']))}</td></tr>" for row in lanes)
    return _layout("وضعیت ضبط", f"""
        <div class="top"><h1>وضعیت ضبط</h1></div><div class="grid">{cards}</div>
        <div class="card section"><table><thead><tr><th>ورکر</th><th>ارتباط</th>
        <th>وضعیت گوگل‌میت</th><th>ثانیه از آخرین تأیید</th><th>دلیل</th><th>کار و مرحله</th>
        <th>آخرین ورود</th><th>فایل معتبر</th><th>تحویل</th><th>خطای کار / بررسی</th>
        <th>آخرین خطا</th><th>راه‌اندازی مجدد</th><th>منابع مرورگر</th></tr></thead>
        <tbody>{rows}</tbody></table></div>
    """, "system")


@app.get("/health")
async def health() -> dict[str, Any]:
    remote_free_slots = sum(
        int(entry.get("slots") or 0)
        for entry in remote_worker_cache.values()
        if _remote_worker_alive(entry) and entry.get("pool") == "free"
    )
    remote_premium_slots = sum(
        int(entry.get("slots") or 0)
        for entry in remote_worker_cache.values()
        if _remote_worker_alive(entry) and entry.get("pool") == "premium"
    )
    remote_free_available_slots = sum(
        int(entry.get("available_slots") or 0)
        for entry in remote_worker_cache.values()
        if _remote_worker_alive(entry) and entry.get("pool") == "free"
    )
    remote_premium_available_slots = sum(
        int(entry.get("available_slots") or 0)
        for entry in remote_worker_cache.values()
        if _remote_worker_alive(entry) and entry.get("pool") == "premium"
    )
    total_free_slots = FREE_MEETING_SLOTS + remote_free_slots
    total_premium_slots = PREMIUM_MEETING_SLOTS + remote_premium_slots
    recorder_profiles = profile_status()
    active_account_ids = sorted({
        str(entry.get("account_id") or "primary")
        for entry in remote_worker_cache.values()
        if _remote_worker_alive(entry)
    })
    return {
        "ok": True,
        "calendar_connected": TOKEN_FILE.exists(),
        "personal_calendar_connections": len(list(USER_TOKEN_DIR.glob("*.json"))),
        "auto_join_users": sum(1 for enabled in state.get("auto_join_all", {}).values() if enabled),
        "bot_email": BOT_EMAIL,
        "admin_recipient_configured": bool(ADMINUSER),
        "max_concurrent_meetings": total_free_slots + total_premium_slots,
        "free_meeting_slots": total_free_slots,
        "premium_reserved_slots": total_premium_slots,
        "local_free_meeting_slots": FREE_MEETING_SLOTS,
        "local_premium_reserved_slots": PREMIUM_MEETING_SLOTS,
        "free_worker_endpoints": len(FREE_WORKER_URLS),
        "premium_worker_endpoints": len(PREMIUM_WORKER_URLS),
        "redis_state": STATE_STORE.ping(),
        "database_backend": "postgresql" if is_postgres() else "sqlite",
        "healthy_free_workers": sum(1 for url in FREE_WORKER_URLS if worker_health_cache.get(url, True)),
        "healthy_premium_workers": sum(1 for url in PREMIUM_WORKER_URLS if worker_health_cache.get(url, True)),
        "auth_guard_enabled": bool(WORKER_AUTH_GUARD_ENABLED),
        "authenticated_free_workers": sum(1 for url in FREE_WORKER_URLS if _recorder_auth_ready(url)),
        "authenticated_premium_workers": sum(1 for url in PREMIUM_WORKER_URLS if _recorder_auth_ready(url)),
        **queue_health_snapshot(),
        "free_queue": sum(1 for item in state.get("join_queue", []) if not bool(item.get("premium"))),
        "premium_queue": sum(1 for item in state.get("join_queue", []) if bool(item.get("premium"))),
        "transcription_concurrency": int(os.environ.get("TRANSCRIPTION_CONCURRENCY", "1")),
        "active_delivery_jobs": int(active_delivery_jobs),
        "pending_delivery_jobs": sum(not job.get("terminal_failure") for job in state.get("pending_deliveries", {}).values()),
        "active_recording_jobs": sum(job.get("status") == "recording" and not job.get("idle_observed_at")
                                     for job in state.get("launched_events", {}).values()),
        "failed_recording_jobs": len(state.get("failed_recordings", {})),
        "failed_delivery_jobs": sum(bool(job.get("terminal_failure")) for job in state.get("pending_deliveries", {}).values()),
        "pending_transcription_jobs": sum(bool(job.get("media_complete") and not job.get("terminal_failure")) for job in state.get("pending_deliveries", {}).values()),
        "recording_spool_free_bytes": shutil.disk_usage(RECORDING_SPOOL).free,
        "load_average_1m": os.getloadavg()[0],
        "delivery_pipeline_busy": bool(active_delivery_jobs or any(not job.get("terminal_failure") for job in state.get("pending_deliveries", {}).values())),
        "remote_workers": sum(1 for entry in remote_worker_cache.values() if _remote_worker_alive(entry)),
        "remote_free_slots": remote_free_slots,
        "remote_premium_slots": remote_premium_slots,
        "remote_free_available_slots": remote_free_available_slots,
        "remote_premium_available_slots": remote_premium_available_slots,
        "autoscaler_enabled": autoscaler_enabled(),
        "recorder_account_profiles": int(recorder_profiles.get("count") or 0),
        "recorder_account_ids": recorder_profiles.get("ids") or [],
        "active_remote_account_ids": active_account_ids,
    }


@app.get("/docs", include_in_schema=False)
async def api_docs(request: Request):
    prefix = request.scope.get("root_path", "").rstrip("/")
    response = get_swagger_ui_html(openapi_url=prefix + app.openapi_url, title="راهنمای API | BeOnMeet",
                                   oauth2_redirect_url=prefix + "/docs/oauth2-redirect")
    return api_document(response, "راهنمای تعاملی API")


@app.get("/docs/oauth2-redirect", include_in_schema=False)
async def docs_oauth_redirect():
    return get_swagger_ui_oauth2_redirect_html()


@app.get("/redoc", include_in_schema=False)
async def api_reference(request: Request):
    prefix = request.scope.get("root_path", "").rstrip("/")
    response = get_redoc_html(openapi_url=prefix + app.openapi_url, title="مرجع API | BeOnMeet", with_google_fonts=False)
    return api_document(response, "مرجع API")


@app.get("/", response_class=HTMLResponse)
@app.get("/fa", response_class=HTMLResponse)
async def home() -> str:
    return render_landing("fa")


@app.get("/en", response_class=HTMLResponse)
async def home_en() -> str:
    return render_landing("en")


@app.get("/landing/site.css")
async def site_css():
    return FileResponse(LANDING_ASSETS / "site.css", media_type="text/css")


@app.get("/landing/metrics.js")
async def landing_script():
    return FileResponse(LANDING_ASSETS / "metrics.js", media_type="text/javascript")


@app.post("/api/landing/metrics", status_code=204)
async def collect_landing_metrics(request: Request):
    if request.headers.get("origin") not in (f"https://{DOMAIN}", str(request.base_url).rstrip("/")):
        raise HTTPException(403, "Invalid origin")
    if request.headers.get("content-type", "").split(";")[0] != "application/json":
        raise HTTPException(415, "Expected JSON")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 2048:
            raise HTTPException(413, "Event too large")
        body.extend(chunk)
    try:
        data = json.loads(body)
    except (ValueError, UnicodeError, RecursionError):
        raise HTTPException(400, "Invalid event")
    if not landing_metrics.validate(data):
        raise HTTPException(400, "Invalid event")
    await asyncio.to_thread(landing_metrics.record, data)
    return Response(status_code=204)


def browser_page(request: Request) -> bool:
    path = request.url.path
    return ("text/html" in request.headers.get("accept", "") and
            (not path.startswith(("/api/", "/internal/", "/health")) or path == "/api/billing/payment-return"))


@app.exception_handler(StarletteHTTPException)
async def browser_error(request: Request, exc: StarletteHTTPException):
    if not browser_page(request):
        return await http_exception_handler(request, exc)
    if request.url.path.startswith("/admin") and exc.status_code in (401,403):
        title, text = "ورود به پنل مدیریت", "برای دریافت لینک ورود تازه، دستور /admin را در ربات BeOnMeet بفرستید."
    elif request.url.path.startswith("/auth/google"):
        title, text = "اتصال تقویم انجام نشد", "دسترسی حساب را در ربات بررسی کنید و از همان‌جا یک لینک اتصال تازه بگیرید."
    elif request.url.path.startswith(("/download/","/recover-premium/")):
        title, text = "فایل در دسترس نیست", "مهلت یا وضعیت دریافت فایل را در گفت‌وگوی ربات بررسی کنید."
    else:
        title, text = ("صفحه پیدا نشد", "لینک را بررسی کنید یا به صفحهٔ اصلی برگردید.") if exc.status_code == 404 else ("درخواست انجام نشد", "لطفاً به صفحهٔ قبلی برگردید و دوباره تلاش کنید.")
    return HTMLResponse(message_page(title, text), status_code=exc.status_code, headers=exc.headers)


@app.exception_handler(RequestValidationError)
async def browser_validation(request: Request, exc: RequestValidationError):
    if not browser_page(request):
        return await request_validation_exception_handler(request, exc)
    return HTMLResponse(message_page("لینک کامل نیست", "لینک را دوباره از ربات باز کنید."), status_code=422)


@app.get("/landing/vazir.woff2")
async def landing_font():
    return FileResponse(LANDING_ASSETS / "vazir.woff2", media_type="font/woff2")


@app.get("/privacy", response_class=HTMLResponse)
@app.get("/privacy-policy", response_class=HTMLResponse)
async def privacy_policy() -> str:
    return document("حریم خصوصی", PRIVACY_FA, section="privacy")


@app.get("/en/privacy", response_class=HTMLResponse)
async def privacy_policy_en() -> str:
    body = """

<span class="eyebrow">Effective 6 October 2026</span>
<h1>BeOnMeet Privacy Policy</h1>
<p>This policy explains how BeOnMeet accesses, uses, stores and shares information when you use the BeOnMeet meeting automation service.</p>
<h2>Information we process</h2>
<p>When you connect Google Calendar, BeOnMeet receives OAuth authorization and read only access to the calendars and events available to the connected Google account. This can include calendar identifiers, event timing, Google Meet links, event status and attendee response information needed to determine whether a meeting should be joined.</p>
<p>We also process Telegram account identifiers required to deliver bot messages and files, service and payment status, operational logs, and meeting media created when you ask BeOnMeet to record a meeting.</p>
<h2>How Google user data is used</h2>
<p>Google Calendar data is used only to provide user facing BeOnMeet functionality: discovering scheduled Google Meet meetings, determining when the recorder should join, avoiding cancelled or declined meetings, preventing duplicate recorder joins, and associating meeting automation with the Telegram user who connected the Google account.</p>
<p>BeOnMeet requests read only Google Calendar scopes. BeOnMeet does not use these permissions to create, modify or delete your Google Calendar events.</p>
<h2>Google API Limited Use</h2>
<p>BeOnMeet's use and transfer of information received from Google APIs adheres to the Google API Services User Data Policy, including the Limited Use requirements. Google user data is not sold, is not used for advertising or ad targeting, and is not transferred to third parties for advertising purposes.</p>
<h2>Storage and retention</h2>
<p>OAuth credentials required to keep your calendar connection active are stored on BeOnMeet infrastructure with access restricted to the service. Minimal scheduling state may be retained so that meetings can be queued, deduplicated and delivered reliably.</p>
<p>Meeting recordings and derived files are processed for delivery to the requesting Telegram user. Temporary delivery files expire after the applicable delivery window. Depending on the plan and output type, a full file download can remain available for up to 72 hours before expiry.</p>
<h2>Sharing</h2>
<p>We disclose data only as necessary to operate the service, including communication with Google APIs for Calendar access and Telegram for bot communication and file delivery, or when required by law. We do not sell personal information.</p>
<h2>Your choices and deletion</h2>
<p>You can turn off automatic meeting detection in the BeOnMeet bot and revoke BeOnMeet's Google access at any time from your Google Account permissions. Revoking Google access prevents future Calendar reads. To request deletion of BeOnMeet account data that remains on the service, contact <a href="mailto:meetrecorderbot@gmail.com">meetrecorderbot@gmail.com</a>.</p>
<h2>Recording responsibility</h2>
<p>Meeting recording can be regulated by local law or organizational policy. The user who requests or enables recording is responsible for obtaining any required notice or consent from meeting participants.</p>
<h2>Security</h2>
<p>We use access controls, isolated service components and operational safeguards intended to protect credentials and meeting data. No internet service can guarantee absolute security.</p>
<h2>Changes</h2>
<p>If our use of Google user data or other material privacy practices change, this policy will be updated before the new use is introduced where required.</p>
<h2>Contact</h2>
<p>Privacy questions and deletion requests: <a href="mailto:meetrecorderbot@gmail.com">meetrecorderbot@gmail.com</a>.</p>
"""
    return document("Privacy Policy", body.replace("<h2>Sharing</h2>", ANALYTICS_EN + "<h2>Sharing</h2>"), "en", "privacy")


@app.get("/terms", response_class=HTMLResponse)
@app.get("/terms-of-service", response_class=HTMLResponse)
async def terms_of_service() -> str:
    return document("شرایط استفاده", TERMS_FA, section="terms")


@app.get("/en/terms", response_class=HTMLResponse)
async def terms_of_service_en() -> str:
    body = """

<span class="eyebrow">Effective 6 October 2026</span>
<h1>BeOnMeet Terms of Service</h1>
<p>These Terms govern use of BeOnMeet. By connecting an account or requesting a recording, you agree to these Terms.</p>
<h2>Service</h2>
<p>BeOnMeet records eligible Google Meet meetings requested by sending the meeting link directly in Telegram, and delivers files through Telegram subject to available capacity and meeting admission.</p>
<h2>Your responsibilities</h2>
<ul><li>You must have the right to connect the Google account you authorize.</li><li>You are responsible for complying with meeting, workplace and local laws, including any notice or consent required before recording participants.</li><li>You may not use BeOnMeet for unlawful surveillance, harassment, unauthorized access or other illegal activity.</li></ul>
<h2>Google and Telegram</h2>
<p>Google Meet, Google Calendar and Telegram are third party services. BeOnMeet is not affiliated with or endorsed by Google or Telegram. Their availability and policies can affect BeOnMeet functionality.</p>
<h2>Availability</h2>
<p>We work to provide reliable joining of meetings explicitly requested by the user and delivery of the resulting files, but admission controls, network conditions, third party outages, capacity limits or meeting configuration can prevent or delay recording. A host may need to admit the recorder.</p>
<h2>Recording-hour credit and temporary files</h2>
<p>BeOnMeet sells prepaid recording hours, not monthly subscriptions. One-time purchases of 2, 6 or 15 hours immediately increase the same non-expiring credit balance. Delivered recordings deduct verified recording time up to the available credit. When the balance is exhausted, new recordings require another top-up. There are no automatic renewals, top-ups, negative wallet balances or overage charges.</p>
<p>Remaining allowance from still-active or prepaid future plans is converted into the non-expiring wallet. Used and already-expired time is not recredited. Legacy unlimited subscribers keep previously agreed rights until the original end date. Temporary recording/download files have expiry periods separate from hour credits.</p>
<h2>Privacy</h2>
<p>Our handling of personal information and Google user data is described in the <a href="/privacy">Privacy Policy</a>.</p>
<h2>Suspension</h2>
<p>We may restrict access when reasonably necessary to protect the service, other users or third parties, or to address fraud, abuse or legal requirements.</p>
<h2>Disclaimer</h2>
<p>BeOnMeet is provided on an as available basis. To the maximum extent permitted by law, we do not guarantee that every meeting will be joined, recorded, transcribed or delivered without interruption or error.</p>
<h2>Contact</h2>
<p>Questions about these Terms: <a href="mailto:meetrecorderbot@gmail.com">meetrecorderbot@gmail.com</a>.</p>
"""
    return document("Terms of Service", body.replace('href="/privacy"', 'href="/en/privacy"'), "en", "terms")


@app.get("/auth/google")
async def auth_google(chat_id: str | None = None) -> RedirectResponse:
    normalized_chat_id = None
    if chat_id:
        try:
            normalized_chat_id = _safe_chat_id(chat_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid Telegram chat id")

    if normalized_chat_id and not AUTO_ALL_MEETINGS_ENABLED:
        raise HTTPException(status_code=404, detail="Personal automatic Calendar recording is temporarily unavailable")
    if normalized_chat_id and not await asyncio.to_thread(is_premium, normalized_chat_id):
        raise HTTPException(status_code=403, detail="Premium required for All meetings")

    flow = google_flow(
        scopes=PERSONAL_SCOPES if normalized_chat_id else LEGACY_SCOPES,
    )
    authorization_url, oauth_state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )
    if normalized_chat_id:
        state.setdefault("oauth_states", {})[oauth_state] = {
            "chat_id": normalized_chat_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
    else:
        state["oauth_state"] = oauth_state
    await save_state()
    return RedirectResponse(authorization_url)


@app.get("/auth/google/callback", response_class=HTMLResponse)
async def auth_google_callback(request: Request, state: str) -> str:
    oauth_entry = globals()["state"].setdefault("oauth_states", {}).pop(state, None)
    legacy_flow = state == globals()["state"].get("oauth_state")
    if not oauth_entry and not legacy_flow:
        raise HTTPException(status_code=400, detail="Invalid OAuth state")

    oauth_chat_id = str((oauth_entry or {}).get("chat_id") or "")
    if oauth_chat_id and not AUTO_ALL_MEETINGS_ENABLED:
        return message_page("ضبط خودکار تقویم فعلاً در دسترس نیست", "لینک جلسه را در تلگرام برای BeOnMeet بفرست.")
    if oauth_chat_id and not await asyncio.to_thread(is_premium, oauth_chat_id):
        raise HTTPException(status_code=403, detail="Premium required for All meetings")

    flow = google_flow(
        state,
        scopes=PERSONAL_SCOPES if oauth_entry else LEGACY_SCOPES,
    )
    callback_url = f"https://{DOMAIN}/auth/google/callback?{request.url.query}"
    flow.fetch_token(authorization_response=callback_url)
    creds = flow.credentials

    chat_id = oauth_chat_id
    if chat_id:
        google_token_file(chat_id).write_text(creds.to_json())
        globals()["state"].setdefault("auto_join_all", {})[chat_id] = True
        await save_state()
        try:
            await tg_text(chat_id, t(chat_id, "auto_enabled"), with_menu=True)
        except Exception as exc:
            print("calendar connect Telegram confirmation error:", repr(exc), flush=True)
        return message_page("تقویم گوگل متصل شد", "حالت خودکار فعال شد. BeOnMeet جلسه‌های گوگل میت را در تقویم‌های این حساب پیدا می‌کند. می‌توانی به تلگرام برگردی.")

    TOKEN_FILE.write_text(creds.to_json())
    globals()["state"]["oauth_state"] = None
    await save_state()
    return message_page("تقویم گوگل متصل شد", "می‌توانی این صفحه را ببندی و به تلگرام برگردی.")


@app.post("/internal/waiting-for-admission")
async def waiting_for_admission(
    request: Request,
    x_beonmeet_secret: str = Header(...),
) -> dict[str, Any]:
    if x_beonmeet_secret != INTERNAL_SECRET:
        raise HTTPException(status_code=403, detail="Forbidden")
    data = await request.json()
    chat_id = str(data.get("userId") or "").strip()
    event_id = str(data.get("eventId") or data.get("botId") or "").strip()
    if not chat_id or not event_id:
        raise HTTPException(status_code=400, detail="Missing recording identity")

    already_notified = False
    if event_id:
        launched = state["launched_events"].get(event_id)
        if not launched or str(launched.get("chat_id")) != chat_id:
            raise HTTPException(status_code=409, detail="Unknown recording identity")
        if launched.get("status") in {"recording", "capturing", "delivering", "completed", "failed"}:
            return {"ok": True, "duplicate": True}
        already_notified = launched.get("status") == "waiting_for_admission"
        launched["status"] = "waiting_for_admission"
        launched["waiting_since"] = datetime.now(timezone.utc).isoformat()
        await save_state()

    if not already_notified:
        await activity(chat_id, "waiting", meet_url=launched.get("meet_url"), job_id=event_id, event_key=f"job:{event_id}:waiting")
        await tg_text(chat_id, recording_message(t(chat_id, "waiting_admission"), launched.get("meet_url"), event_id))
    return {"ok": True}


@app.post("/internal/recording-started")
async def recording_started(
    request: Request,
    x_beonmeet_secret: str = Header(...),
) -> dict[str, Any]:
    if x_beonmeet_secret != INTERNAL_SECRET:
        raise HTTPException(status_code=403, detail="Forbidden")
    data = await request.json()
    chat_id = str(data.get("userId") or "").strip()
    event_id = str(data.get("eventId") or data.get("botId") or "").strip()
    if not chat_id or not event_id:
        raise HTTPException(status_code=400, detail="Missing recording identity")

    if data.get("eventId") and data.get("botId") and data["eventId"] != data["botId"]:
        raise HTTPException(409, "Conflicting recording identity")
    launched = state["launched_events"].get(event_id)
    if not launched or str(launched.get("chat_id")) != chat_id:
        raise HTTPException(status_code=409, detail="Unknown recording identity")
    if launched.get("status") in {"delivering", "completed", "failed", "failed_delivery"}:
        return {"ok": True, "duplicate": True, "recording_limit_seconds": 0}
    signal = data.get("stage")
    if signal:
        if signal != "joined" and signal not in RECORDER_FAILURES:
            raise HTTPException(400, "Invalid recorder stage")
        if launched.get("status") == "recording":
            return {"ok": True, "duplicate": True}
        if signal == "joined":
            launched.pop("failure_signal", None)
            launched.setdefault("joined_at", datetime.now(timezone.utc).isoformat())
            lane_history(launched)["entry"] = launched["joined_at"]
        else:
            launched["failure_signal"] = signal
            history = lane_history(launched)
            history["last_failure"] = signal
            if signal in {"browser_failure", "navigation_failure", "authentication_required"}:
                history["recheck_after"] = datetime.now(timezone.utc).timestamp()
            await save_state()
            return {"ok": True}
    if data.get("extendFrom") is not None:
        # A repeated request carries the old reservation value and cannot add
        # credit twice. All concurrent sessions share this same allocation lock.
        async with shared_chrome_dispatch_lock:
            if state["launched_events"].get(event_id) is not launched or launched.get("status") not in {"capturing", "recording"}:
                return {"ok": True, "recording_limit_seconds": 0}
            current = launched.get("reserved_seconds")
            if current is not None and int(data["extendFrom"]) == int(current):
                additional = await reserve_recording_seconds(chat_id, bool(launched.get("premium")))
                if additional:
                    launched["reserved_seconds"] = int(current) + additional
                    await save_state()
        return {"ok": True, "recording_limit_seconds": launched.get("reserved_seconds")}
    if int(data.get("captureBytes") or 0) > 0:
        launched["chunk_persisted"] = True
    # The guarded local overlay reports actual entry and persisted data
    # independently. Either callback may arrive first or be replayed.
    require_entry = WORKER_AUTH_GUARD_ENABLED and launched.get("worker_url") in {*FREE_WORKER_URLS, *PREMIUM_WORKER_URLS}
    verified = launched.get("chunk_persisted") and (not require_entry or launched.get("joined_at"))
    stage = "recording" if verified else "capturing"
    if launched.get("status") != "recording" and launched.get("status") != stage:
        launched["status"] = stage
        if verified:
            launched.setdefault("recording_started_at", datetime.now(timezone.utc).isoformat())
            launched.pop("failure_signal", None)
        else:
            launched.setdefault("capture_initializing_at", datetime.now(timezone.utc).isoformat())
        await save_state()
        await activity(chat_id, stage, meet_url=launched.get("meet_url"), job_id=event_id, event_key=f"job:{event_id}:{stage}")
        key = "recording_started" if verified else "capture_unconfirmed"
        if verified or not require_entry or launched.get("joined_at"):
            asyncio.create_task(notify_capture_progress(chat_id, key, launched.get("meet_url"), event_id))
    elif not verified:
        await save_state()
    return {"ok": True, "recording_limit_seconds": launched.get("reserved_seconds")}


async def notify_capture_progress(chat_id: str, key: str, link: str, event_id: str) -> None:
    try:
        job = state["launched_events"].get(event_id) or {}
        if job.get("status") != ("recording" if key == "recording_started" else "capturing"):
            return
        await asyncio.wait_for(tg_text(chat_id, recording_message(t(chat_id, key), link, event_id)), timeout=30)
    except Exception as exc:
        print(f"capture progress notification failed job={event_id}: {type(exc).__name__}", flush=True)


def recording_message(message: str, meeting_link: str | None, event_id: str = "") -> str:
    code = normalize_meet_url(str(meeting_link or "")).rsplit("/", 1)[-1]
    return f"{message}\n\n{code or event_id[-12:]}"


def assert_recording_path(raw_path: Path) -> None:
    if not (raw_path.is_relative_to(RECORDING_ROOT) or raw_path.is_relative_to(RECORDING_SPOOL)):
        raise HTTPException(status_code=400, detail="Invalid recording path")


async def run_media_command(args: list[str], **kwargs: Any) -> None:
    async with MEDIA_SEMAPHORE:
        await asyncio.to_thread(subprocess.run, args, **kwargs)


async def _process_recording_inner(data: dict[str, Any], raw_path: Path) -> dict[str, Any]:
    assert_recording_path(raw_path)
    if not raw_path.exists() or not raw_path.is_file():
        raise HTTPException(status_code=404, detail="Recording not found")

    chat_id = str(data.get("userId", "")).strip()
    if not chat_id:
        raise HTTPException(status_code=400, detail="Missing userId")
    filename = str(data.get("filename") or raw_path.name)
    meeting_link = normalize_meet_url(str(data.get("meetingLink") or ""))
    req = state.get("requests", {}).get(meeting_link, {}) if meeting_link else {}
    who = requester_summary(req, chat_id)

    recipients = [
        {
            "chat_id": chat_id,
            "caption": recording_message(t(chat_id, "recording_ready_caption"), meeting_link, str(data.get("eventId") or data.get("botId") or "")),
        }
    ]
    if ADMINUSER and ADMINUSER != chat_id and os.environ.get("SEND_ADMIN_RECORDING_COPIES", "false").lower() in {"1", "true", "yes"}:
        admin_caption = (
            "🎥 یک ضبط جدید آماده شد\n\n"
            f"👤 درخواست دهنده:\n{who}\n"
            f"🔗 جلسه: {meeting_link or str(data.get('meetingLink') or 'نامشخص')}"
        )
        recipients.append({"chat_id": ADMINUSER, "caption": admin_caption})

    try:
        pending_id = str(data.get("_pending_id") or "")
        pending_state = state.setdefault("pending_deliveries", {}).get(pending_id) if pending_id else None
        premium_active = (bool(pending_state["premium"]) if pending_state is not None and "premium" in pending_state
                          else await asyncio.to_thread(is_premium, chat_id))
        if pending_state is not None and "premium" not in pending_state:
            pending_state["premium"] = premium_active
            await save_state()
        delivery_path = raw_path
        delivery_filename = filename
        # The recorder already produces a finalized capture. Telegram accepts
        # WebM/MP4 documents directly, and the large-file download path handles
        # files above the upload limit. Do not spend minutes re-encoding an
        # otherwise valid recording on the shared controller.

        if pending_state is not None and not pending_state.get("media_verified"):
            try:
                async with MEDIA_SEMAPHORE:
                    duration = await asyncio.to_thread(verified_duration, raw_path)
            except (ValueError, subprocess.CalledProcessError):
                # A finalized immutable artifact with no playable A/V cannot
                # become valid on retry. Preserve it and report permanent failure.
                pending_state["attempts"] = PENDING_DELIVERY_MAX_ATTEMPTS
                pending_state["terminal_failure"] = True
                await save_state()
                raise
            pending_state["duration"] = duration
            pending_state["media_verified"] = True
            lane_history(state.get("launched_events", {}).get(pending_id))["recorded"] = datetime.now(timezone.utc).isoformat()
            await save_state()
        video_already_delivered = bool((pending_state or {}).get("video_delivered"))
        # Preserve the old accounting identity on retries of recordings whose
        # video was delivered by the previous standard-MP4 implementation.
        # New deliveries persist their original filename before upload.
        if pending_state is not None:
            if "delivery_filename" not in pending_state:
                if video_already_delivered and not premium_active and raw_path.stat().st_size <= 49 * 1024 * 1024:
                    pending_state["delivery_filename"] = f"{Path(filename).stem}.mp4"
                else:
                    pending_state["delivery_filename"] = filename
                await save_state()
            delivery_filename = str(pending_state["delivery_filename"])

        if not video_already_delivered:
            if not (pending_state or {}).get("finish_notified"):
                await tg_text(chat_id, recording_message(t(chat_id, "recording_finished"), meeting_link, pending_id))
                if pending_state is not None:
                    pending_state["finish_notified"] = True
                    await save_state()
            await send_recording_to_recipients(recipients[:1], delivery_path, delivery_filename, premium_at_recording=premium_active)
            if pending_state is not None:
                pending_state["video_delivered"] = True
                pending_state["video_delivered_at"] = datetime.now(timezone.utc).isoformat()
                lane_history(state.get("launched_events", {}).get(pending_id)).update(delivered=pending_state["video_delivered_at"], failures=0)
                pending_state["updated_at"] = datetime.now(timezone.utc).isoformat()
                await save_state()
            if len(recipients) > 1:
                try:
                    await send_recording_to_recipients(recipients[1:], delivery_path, delivery_filename, premium_at_recording=premium_active)
                except Exception as exc:
                    print(f"admin video copy error job={pending_id}: {type(exc).__name__}", flush=True)
        reported_seconds = max(0, int((pending_state or {}).get("duration") or data.get("duration") or 0))
        if reported_seconds == 0:
            # Upstream callbacks sometimes omit duration. Read the real WebM
            # metadata so a missing field cannot silently bypass paid quotas.
            reported_seconds = max(0, int(await asyncio.to_thread(_audio_duration_seconds, raw_path)))
        if not (pending_state or {}).get("billing_committed"):
            await asyncio.to_thread(
                record_recording,
                chat_id,
                meeting_link,
                delivery_filename,
                int(delivery_path.stat().st_size),
                reported_seconds,
                (pending_state or {}).get("reserved_seconds"),
            )
            if pending_state is not None:
                pending_state["billing_committed"] = True
                await save_state()

        if premium_active:
            audio_already_delivered = bool((pending_state or {}).get("audio_delivered"))
            transcript_already_delivered = bool((pending_state or {}).get("transcript_delivered"))
            audio_delivery_error: Exception | None = None
            transcript_processing_error: Exception | None = None

            if not (audio_already_delivered and transcript_already_delivered):
                audio_path = raw_path.with_suffix(".mp3")
                try:
                    # Speech-friendly mono audio keeps most meetings under Telegram's
                    # 50 MB Bot API upload cap. Very long meetings transparently fall
                    # back to the secure expiring download link.
                    await run_media_command(
                        [
                            "ffmpeg",
                            "-y",
                            "-i",
                            str(raw_path),
                            "-vn",
                            "-ac",
                            "1",
                            "-ar",
                            "44100",
                            "-c:a",
                            "libmp3lame",
                            "-b:a",
                            "64k",
                            str(audio_path),
                        ],
                        check=True,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )

                    if not audio_already_delivered:
                        try:
                            await send_audio_to_recipients(
                                [{
                                    "chat_id": chat_id,
                                    "caption": recording_message(t(chat_id, "audio_ready_caption"), meeting_link, pending_id),
                                }],
                                audio_path,
                                f"{Path(filename).stem}.mp3",
                                premium_at_recording=True,
                            )
                            if pending_state is not None:
                                pending_state["audio_delivered"] = True
                                pending_state["audio_delivered_at"] = datetime.now(timezone.utc).isoformat()
                                pending_state["updated_at"] = datetime.now(timezone.utc).isoformat()
                                await save_state()
                            audio_already_delivered = True
                        except Exception as exc:
                            audio_delivery_error = exc
                            print("audio delivery error:", repr(exc), flush=True)

                        # Admin copy is best effort and must never cause a duplicate
                        # user delivery or block transcript generation.
                        if audio_already_delivered and ADMINUSER and ADMINUSER != chat_id and os.environ.get("SEND_ADMIN_RECORDING_COPIES", "false").lower() in {"1", "true", "yes"}:
                            try:
                                await send_audio_to_recipients(
                                    [{
                                        "chat_id": ADMINUSER,
                                        "caption": (
                                            "🎧 فایل صوتی نسخه ویژه\n\n"
                                            f"👤 درخواست دهنده:\n{who}\n"
                                            f"🔗 جلسه: {meeting_link or 'نامشخص'}"
                                        ),
                                    }],
                                    audio_path,
                                    f"{Path(filename).stem}.mp3",
                                    premium_at_recording=True,
                                )
                            except Exception as exc:
                                print("admin audio copy error:", repr(exc), flush=True)

                    if not transcript_already_delivered and not data.get("_media_only") and audio_delivery_error is None:
                        try:
                            await tg_text(chat_id, recording_message(t(chat_id, "transcribing"), meeting_link, pending_id))
                            async with TRANSCRIPTION_SEMAPHORE:
                                try:
                                    transcript, detected_language = await asyncio.to_thread(
                                        transcribe_audio_local,
                                        audio_path,
                                    )
                                except Exception as primary_transcription_error:
                                    # The selected primary STT model can fail under CPU/RAM
                                    # damaged tail in an abruptly ended WebM. Retry once
                                    # with the smaller recovery model before surfacing an
                                    # error to the user or leaving the stage pending.
                                    print(
                                        "primary transcription failed; trying recovery model:",
                                        repr(primary_transcription_error),
                                        flush=True,
                                    )
                                    transcript, detected_language = await asyncio.to_thread(
                                        transcribe_audio_recovery_fast,
                                        audio_path,
                                    )

                            if transcript:
                                transcript_path = raw_path.with_name(
                                    f"{raw_path.stem}_transcript.txt"
                                )
                                try:
                                    transcript_path.write_text(
                                        t(chat_id, "transcript_header")
                                        + "\n"
                                        + t(chat_id, "transcript_warning")
                                        + "\n"
                                        + t(
                                            chat_id,
                                            "transcript_detected",
                                            languages=detected_language,
                                        )
                                        + "\n\n"
                                        + transcript,
                                        encoding="utf-8",
                                    )
                                    with transcript_path.open("rb") as fp:
                                        await telegram(
                                            "sendDocument",
                                            {
                                                "chat_id": chat_id,
                                                "caption": recording_message(t(chat_id, "transcript_ready_caption"), meeting_link, pending_id),
                                            },
                                            {
                                                "document": (
                                                    f"{Path(filename).stem}-transcript.txt",
                                                    fp,
                                                    "text/plain",
                                                )
                                            },
                                        )

                                    if pending_state is not None:
                                        pending_state["transcript_delivered"] = True
                                        pending_state["transcript_delivered_at"] = datetime.now(timezone.utc).isoformat()
                                        pending_state["updated_at"] = datetime.now(timezone.utc).isoformat()
                                        await save_state()
                                    transcript_already_delivered = True

                                    if ADMINUSER and ADMINUSER != chat_id and os.environ.get("SEND_ADMIN_RECORDING_COPIES", "false").lower() in {"1", "true", "yes"}:
                                        try:
                                            with transcript_path.open("rb") as fp:
                                                await telegram(
                                                    "sendDocument",
                                                    {
                                                        "chat_id": ADMINUSER,
                                                        "caption": (
                                                            "📝 متن جلسه نسخه ویژه\n\n"
                                                            f"👤 درخواست دهنده:\n{who}\n"
                                                            f"🔗 جلسه: {meeting_link or 'نامشخص'}"
                                                        ),
                                                    },
                                                    {
                                                        "document": (
                                                            f"{Path(filename).stem}-transcript.txt",
                                                            fp,
                                                            "text/plain",
                                                        )
                                                    },
                                                )
                                        except Exception as exc:
                                            print("admin transcript copy error:", repr(exc), flush=True)
                                finally:
                                    transcript_path.unlink(missing_ok=True)
                            else:
                                await tg_text(chat_id, recording_message(t(chat_id, "transcript_empty"), meeting_link, pending_id))
                                if pending_state is not None:
                                    pending_state["transcript_delivered"] = True
                                    pending_state["transcript_empty"] = True
                                    pending_state["updated_at"] = datetime.now(timezone.utc).isoformat()
                                    await save_state()
                                transcript_already_delivered = True
                        except Exception as exc:
                            transcript_processing_error = exc
                            print("transcription error:", repr(exc), flush=True)
                            if not bool(data.get("_silent_retry")):
                                try:
                                    await tg_text(chat_id, recording_message(t(chat_id, "transcript_error"), meeting_link, pending_id))
                                except Exception as notify_exc:
                                    print("transcript error notification failed:", repr(notify_exc), flush=True)
                finally:
                    audio_path.unlink(missing_ok=True)

            # Never delete the source recording while a Premium deliverable is
            # incomplete. Recovery retries only the missing stage because the
            # per-stage flags above are persisted in Redis state.
            if audio_delivery_error is not None or transcript_processing_error is not None:
                raise RuntimeError(
                    "premium downstream delivery incomplete: "
                    f"audio={audio_delivery_error!r} transcript={transcript_processing_error!r}"
                )
            if data.get("_media_only") and not transcript_already_delivered:
                return {"ok": True, "deferred": True}

        return {"ok": True, "admin_copy": bool(ADMINUSER and os.environ.get("SEND_ADMIN_RECORDING_COPIES", "false").lower() in {"1", "true", "yes"}), "premium": premium_active}
    except Exception as exc:
        # Do not tell the user that Telegram delivery failed when the recording
        # itself was already delivered successfully. Premium audio/transcript
        # stages have their own error handling and are retried from the retained
        # source by delivery_recovery_loop().
        pending_id_after_failure = str(data.get("_pending_id") or "")
        pending_after_failure = (
            state.setdefault("pending_deliveries", {}).get(pending_id_after_failure)
            if pending_id_after_failure
            else None
        )
        video_delivered_after_failure = bool(
            (pending_after_failure or {}).get("video_delivered")
        )
        if not bool(data.get("_silent_retry")) and not video_delivered_after_failure:
            await tg_text(chat_id, recording_message(t(chat_id, "delivery_error"), meeting_link, pending_id_after_failure))
        elif video_delivered_after_failure:
            print(
                "recording delivered; downstream Premium output remains pending:",
                repr(exc),
                flush=True,
            )
        raise HTTPException(status_code=502, detail=str(exc))


async def _process_recording_locked(data: dict[str, Any], raw_path: Path) -> dict[str, Any]:
    global active_delivery_jobs

    chat_id = str(data.get("userId") or "").strip()
    event_id = str(data.get("botId") or data.get("eventId") or "").strip()
    pending_id = event_id or f"{chat_id}:{raw_path.name}"
    pending = state.setdefault("pending_deliveries", {}).get(pending_id) or {}
    attempts = int(pending.get("attempts") or 0) + 1
    state["pending_deliveries"][pending_id] = {
        **pending,
        "event_id": event_id,
        "chat_id": chat_id,
        "file_path": str(raw_path),
        "source_name": raw_path.name,
        "filename": str(data.get("filename") or raw_path.name),
        "meeting_link": str(data.get("meetingLink") or ""),
        "duration": int(data.get("duration") or 0),
        "attempts": attempts,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "last_error": "",
    }
    if event_id:
        launched = state.setdefault("launched_events", {}).setdefault(event_id, {})
        launched["status"] = "delivering"
        launched["delivery_started_at"] = datetime.now(timezone.utc).isoformat()
    await save_state()

    active_delivery_jobs += 1
    try:
        data = {**data, "_pending_id": pending_id}
        result = await _process_recording_inner(data, raw_path)
        if result.get("deferred"):
            current = state["pending_deliveries"][pending_id]
            current["media_complete"] = True
            current["attempts"] = 0
            current["updated_at"] = (datetime.now(timezone.utc) - timedelta(seconds=60)).isoformat()
            await save_state()
            return result
        state.setdefault("completed_deliveries", {})[pending_id] = {
            "chat_id": chat_id,
            "source_path": str(raw_path),
            "filename": str(data.get("filename") or raw_path.name),
            "meeting_link": str(data.get("meetingLink") or ""),
            "completed_at": datetime.now(timezone.utc).isoformat(),
        }
        state.setdefault("pending_deliveries", {}).pop(pending_id, None)
        state.setdefault("launched_events", {}).pop(event_id, None)
        await save_state()
        raw_path.unlink(missing_ok=True)
        recovered_path = str(pending.get("recovered_source_path") or "")
        if recovered_path:
            recovered = Path(recovered_path)
            try:
                # Remove only the exact recovered source, after the durable
                # completion receipt; never delete a changed/reused path.
                if (recovered.resolve() == recovered and recovered.is_relative_to(RECORDING_ROOT)
                    and recovered.is_file() and recovered.stat().st_size == int(pending["recovered_source_size"])):
                    recovered.unlink()
            except OSError:
                print(f"recovered source cleanup deferred job={event_id}", flush=True)
        return result
    except Exception as exc:
        current = state.setdefault("pending_deliveries", {}).get(pending_id)
        if current is not None:
            current["last_error"] = repr(exc)[:1000]
            current["updated_at"] = datetime.now(timezone.utc).isoformat()
            await save_state()
        raise
    finally:
        active_delivery_jobs = max(0, active_delivery_jobs - 1)


async def _process_recording(data: dict[str, Any], raw_path: Path) -> dict[str, Any]:
    """Serialize delivery per meeting so endpoint retries and recovery cannot race."""
    chat_id = str(data.get("userId") or "").strip()
    event_id = str(data.get("botId") or data.get("eventId") or "").strip()
    pending_id = event_id or f"{chat_id}:{raw_path.name}"
    lock = delivery_locks.setdefault(pending_id, asyncio.Lock())

    async with lock:
        # HTTP 200 tells the recorder it may delete its only copy. Never return
        # success for a missing file unless a matching persisted completion
        # receipt proves that the video was actually delivered to Telegram.
        if not raw_path.exists():
            receipt = state.setdefault("completed_deliveries", {}).get(pending_id) or {}
            if (
                str(receipt.get("chat_id") or "") == chat_id
                and str(receipt.get("source_path") or "") == str(raw_path)
                and str(receipt.get("filename") or "") == str(data.get("filename") or raw_path.name)
                and receipt.get("completed_at")
            ):
                return {"ok": True, "duplicate": True, "pending_id": pending_id}
            raise HTTPException(status_code=404, detail="Recording source missing: no verified delivery receipt")
        return await _process_recording_locked(data, raw_path)


async def accept_recording(data: dict[str, Any], source: Path) -> dict[str, Any]:
    """Acknowledge only a verified, durable recording and persisted queue entry.

    Both legacy shared-path and streamed uploads use the same job identity.
    Media and Telegram work happen independently of the recorder HTTP callback.
    """
    event_id = str(data.get("botId") or data.get("eventId") or "").strip()
    chat_id = str(data.get("userId") or "").strip()
    if not event_id or not chat_id:
        raise HTTPException(400, "Missing recording identity")
    if data.get("eventId") and data.get("botId") and data["eventId"] != data["botId"]:
        raise HTTPException(409, "Conflicting recording identity")
    link = normalize_meet_url(str(data.get("meetingLink") or ""))
    # Completed/persisted duplicates can be acknowledged even while the same
    # job's transcription holds the delivery lock for minutes.
    prior = state["completed_deliveries"].get(event_id) or state["pending_deliveries"].get(event_id)
    if prior and (prior.get("completed_at") or prior.get("persisted_at") and Path(str(prior.get("file_path") or "")).is_file()):
        expected_link = normalize_meet_url(str(prior.get("meeting_link") or ""))
        if str(prior.get("chat_id") or "") != chat_id or (link and expected_link and link != expected_link):
            raise HTTPException(409, "Recording owner or meeting mismatch")
        await save_state()
        return {"ok": True, "duplicate": True, "pending_id": event_id}
    lock = delivery_locks.setdefault(event_id, asyncio.Lock())
    async with lock:
        launched = state["launched_events"].get(event_id) or {}
        pending = state["pending_deliveries"].get(event_id)
        completed = state["completed_deliveries"].get(event_id)
        prior = completed or pending or launched
        expected_link = normalize_meet_url(str(prior.get("meeting_link") or prior.get("meet_url") or ""))
        if str(prior.get("chat_id") or "") != chat_id or (link and expected_link and link != expected_link):
            raise HTTPException(409, "Recording owner or meeting mismatch")
        link = expected_link or link
        if completed:
            return {"ok": True, "duplicate": True, "pending_id": event_id}
        if pending and pending.get("persisted_at") and Path(str(pending.get("file_path") or "")).is_file():
            # A retry may arrive after the worker lost its HTTP response.
            await save_state()
            return {"ok": True, "duplicate": True, "pending_id": event_id}
        assert_recording_path(source)
        try:
            if not source.is_file():
                raise HTTPException(404, "Recording source missing")
            source_size = source.stat().st_size
        except PermissionError as exc:
            raise HTTPException(503, "Recording source temporarily unreadable") from exc
        expected_size = int(data.get("size") or 0)
        if expected_size and expected_size != source_size:
            raise HTTPException(400, "Incomplete recording source")
        suffix = source.suffix.lower()
        if suffix not in {".webm", ".mp4", ".mkv"}:
            raise HTTPException(400, "Unsupported recording format")
        destination = RECORDING_SPOOL / (recording_key(event_id) + suffix)
        try:
            await asyncio.to_thread(persist_source, source, destination)
        except OSError as exc:
            raise HTTPException(503, "Recording source could not be persisted") from exc
        if expected_size and destination.stat().st_size != expected_size:
            raise HTTPException(409, "Recording changed during durable handoff")
        # A stable filename makes the existing wallet/recordings transaction
        # idempotent even across repeated upload attempts and process restarts.
        name = str((pending or {}).get("filename") or f"BeOnMeet-{link.rsplit('/', 1)[-1]}-{recording_key(event_id)[:16]}{suffix}")
        state["pending_deliveries"][event_id] = {
            **(pending or {}), "event_id": event_id, "chat_id": chat_id,
            "file_path": str(destination), "source_name": destination.name,
            "filename": name, "meeting_link": link, "duration": 0,
            "premium": bool(launched.get("premium")) if launched else bool((pending or {}).get("premium")),
            "reserved_seconds": launched.get("reserved_seconds") if launched else (pending or {}).get("reserved_seconds"),
            "attempts": int((pending or {}).get("attempts") or 0),
            "updated_at": (datetime.now(timezone.utc) - timedelta(seconds=60)).isoformat(),
            "persisted_at": datetime.now(timezone.utc).isoformat(),
        }
        if launched:
            launched["status"] = "delivering"
        state["failed_recordings"].pop(event_id, None)
        await save_state()
        await activity(chat_id, "handoff", meet_url=link, job_id=event_id, event_key=f"job:{event_id}:handoff")
        print(f"recording persisted job={event_id} bytes={destination.stat().st_size}", flush=True)
        return {"ok": True, "pending_id": event_id, "persisted": True}


async def run_pending_delivery(pending_id: str, data: dict[str, Any], path: Path) -> None:
    try:
        await _process_recording(data, path)
    except Exception as exc:
        print(f"pending delivery recovery error job={pending_id}: {type(exc).__name__}", flush=True)
    finally:
        delivery_tasks.pop(pending_id, None)
        delivery_task_stages.pop(pending_id, None)


async def delivery_recovery_loop() -> None:
    await asyncio.sleep(5)

    # Pending deliveries are retried by the generic idempotent loop below.
    # Per-meeting locks prevent endpoint/recovery races and per-stage flags
    # resume only the missing Premium deliverables.

    while True:
        try:
            pending_items = list(state.setdefault("pending_deliveries", {}).items())
            pending_items.sort(key=lambda item: bool((item[1] or {}).get("video_delivered")))
            if not pending_items:
                # Never infer a meeting from arbitrary files on disk. Recovery is
                # allowed only from an exact pending-delivery record that carries
                # the original event id and exact recorder file path.
                await asyncio.sleep(3)
                continue

            for pending_id, pending in pending_items:
                if pending_id in delivery_tasks or (pending_id in delivery_locks and delivery_locks[pending_id].locked()):
                    continue

                pending = pending or {}
                stage = "transcript" if pending.get("media_complete") else "media"
                limit = 1 if stage == "transcript" else DELIVERY_CONCURRENCY
                if sum(v == stage for v in delivery_task_stages.values()) >= limit:
                    continue
                attempts = int(pending.get("attempts") or 0)
                # A temporary encoding or directory-permission failure must not
                # permanently strand a paid recording after only eight attempts.
                # Keep the already-delivered video stage idempotent and resume
                # just the missing audio/transcript from the preserved WebM.
                if attempts >= PENDING_DELIVERY_MAX_ATTEMPTS:
                    launched = state["launched_events"].get(pending_id)
                    if not pending.get("terminal_failure") or launched and launched.get("status") != "failed_delivery":
                        pending["terminal_failure"] = True
                        if launched:
                            launched["status"] = "failed_delivery"
                        await save_state()
                        await activity(pending.get("chat_id"), "delivery_failed", "retry_exhausted", pending.get("meeting_link"), pending_id, f"job:{pending_id}:delivery_failed")
                    if not pending.get("recovery_exhausted_notified"):
                        chat_id = str(pending.get("chat_id") or "")
                        if chat_id:
                            try:
                                await tg_text(chat_id, recording_message(t(chat_id, "delivery_recovery_exhausted" if pending.get("video_delivered") else "delivery_failed_terminal"), pending.get("meeting_link"), pending_id))
                                pending["recovery_exhausted_notified"] = True
                                pending["terminal_failure"] = True
                                await save_state()
                            except Exception as notify_error:
                                print("delivery recovery exhaustion notification failed:", type(notify_error).__name__, flush=True)
                    continue

                event_id_for_retry = str(pending.get("event_id") or "").strip()
                chat_id_for_retry = str(pending.get("chat_id") or "").strip()
                stored_file_path = str(pending.get("file_path") or "").strip()
                if not event_id_for_retry or not chat_id_for_retry or not stored_file_path:
                    print(
                        f"dropping unsafe pending delivery {pending_id}: "
                        "missing exact event/chat/file identity",
                        flush=True,
                    )
                    pending["attempts"] = PENDING_DELIVERY_MAX_ATTEMPTS
                    pending["terminal_failure"] = True
                    await save_state()
                    continue

                # The pending key must be the exact event id. This prevents an old
                # retained file from being associated with a later meeting by user id.
                if str(pending_id) != event_id_for_retry:
                    print(
                        f"dropping unsafe pending delivery {pending_id}: "
                        f"event mismatch {event_id_for_retry}",
                        flush=True,
                    )
                    pending["attempts"] = PENDING_DELIVERY_MAX_ATTEMPTS
                    pending["terminal_failure"] = True
                    await save_state()
                    continue

                raw_path = Path(stored_file_path).resolve()
                try:
                    assert_recording_path(raw_path)
                except HTTPException:
                    print(
                        f"dropping unsafe pending delivery {pending_id}: "
                        "file is outside recording root",
                        flush=True,
                    )
                    pending["terminal_failure"] = True
                    pending["attempts"] = PENDING_DELIVERY_MAX_ATTEMPTS
                    await save_state()
                    continue
                if not raw_path.exists() or not raw_path.is_file():
                    pending["attempts"] = PENDING_DELIVERY_MAX_ATTEMPTS
                    pending["terminal_failure"] = True
                    missing_event_id = str((pending or {}).get("event_id") or "")
                    if missing_event_id:
                        launched = state.setdefault("launched_events", {}).get(missing_event_id) or {}
                        if str(launched.get("status") or "") == "delivering":
                            state["launched_events"].pop(missing_event_id, None)
                    await save_state()
                    print(f"dropped stale pending delivery {pending_id}: source file is gone", flush=True)
                    continue
                updated_raw = str((pending or {}).get("updated_at") or "")
                try:
                    updated = isoparse(updated_raw) if updated_raw else datetime.now(timezone.utc) - timedelta(minutes=10)
                except Exception:
                    updated = datetime.now(timezone.utc) - timedelta(minutes=10)
                if datetime.now(timezone.utc) - updated < timedelta(seconds=min(900, 15 * 2 ** min(attempts, 6))):
                    continue

                recovery_data = {
                    "userId": str((pending or {}).get("chat_id") or ""),
                    "eventId": str((pending or {}).get("event_id") or ""),
                    "botId": str((pending or {}).get("event_id") or ""),
                    "meetingLink": str((pending or {}).get("meeting_link") or ""),
                    "filename": str((pending or {}).get("filename") or raw_path.name),
                    "duration": int((pending or {}).get("duration") or 0),
                    "_silent_retry": True,
                    "_media_only": stage == "media",
                }
                print(f"retrying pending delivery {pending_id} attempt={attempts + 1}", flush=True)
                delivery_task_stages[pending_id] = stage
                delivery_tasks[pending_id] = asyncio.create_task(run_pending_delivery(pending_id, recovery_data, raw_path))
        except Exception as exc:
            print("delivery recovery loop error:", repr(exc), flush=True)

        await asyncio.sleep(3)


@app.post("/internal/recording-ready")
async def recording_ready(
    request: Request,
    x_beonmeet_secret: str = Header(...),
) -> dict[str, Any]:
    if x_beonmeet_secret != INTERNAL_SECRET:
        raise HTTPException(status_code=403, detail="Forbidden")
    data = await request.json()
    raw_path = Path(str(data.get("filePath", ""))).resolve()
    return await accept_recording(data, raw_path)


@app.post("/internal/recording-upload")
async def recording_upload(
    request: Request,
    x_beonmeet_secret: str = Header(...),
    x_beonmeet_meta: str = Header(...),
) -> dict[str, Any]:
    """Receive a recording stream from a recorder worker.

    This removes the shared-filesystem requirement, so recorder workers can live
    on separate servers later. Existing local-path delivery remains supported by
    /internal/recording-ready as a rollback path.
    """
    if x_beonmeet_secret != INTERNAL_SECRET:
        raise HTTPException(status_code=403, detail="Forbidden")

    try:
        padded = x_beonmeet_meta + "=" * (-len(x_beonmeet_meta) % 4)
        meta = json.loads(base64.urlsafe_b64decode(padded.encode()).decode())
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid recording metadata")

    suffix = Path(str(meta.get("filename") or "recording.webm")).suffix or ".webm"
    raw_path = (RECORDING_SPOOL / f"incoming-{uuid.uuid4().hex}{suffix}").resolve()
    try:
        raw_path.relative_to(RECORDING_SPOOL)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid recording path")

    received = 0
    try:
        with raw_path.open("wb") as fp:
            async for chunk in request.stream():
                if not chunk:
                    continue
                received += len(chunk)
                fp.write(chunk)
        if received <= 0:
            raise HTTPException(status_code=400, detail="Empty recording upload")

        expected = int(meta.get("size") or 0)
        if expected and expected != received:
            raise HTTPException(
                status_code=400,
                detail=f"Recording size mismatch: expected {expected}, received {received}",
            )

        meta["filePath"] = str(raw_path)
        meta["size"] = received
        return await accept_recording(meta, raw_path)
    finally:
        # Only the disposable ingress copy is removed. A published spool source
        # survives any processing or Telegram failure, including HTTP retries.
        raw_path.unlink(missing_ok=True)
