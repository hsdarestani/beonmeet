#!/usr/bin/env python3
"""Exercise the actual timeline schema, queries, deduplication and rendering."""
import ast
import html
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

root = Path(__file__).resolve().parents[1]
source = (root / "app/admin_panel.py").read_text()
tree = ast.parse(source)
init = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "init_db")
scripts = [n.value for n in ast.walk(init) if isinstance(n, ast.Constant)
           and isinstance(n.value, str) and "CREATE TABLE IF NOT EXISTS user_activity" in n.value]
assert len(scripts) == 2
db = sqlite3.connect(":memory:")
db.row_factory = sqlite3.Row
db.executescript(next(s for s in scripts if "PRAGMA" in s))
# Re-running schema is safe and never removes older data.
db.executescript(next(s for s in scripts if "PRAGMA" in s))
names = {"record_user_activity", "user_activity_rows", "render_user_activity", "_activity_timestamp", "_esc"}
nodes = [n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name in names)
         or (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in {"ACTIVITY_LABELS", "ACTIVITY_DETAILS"} for t in n.targets))]
env = dict(_db=lambda: db, utcnow=lambda: datetime.now(timezone.utc), secrets=secrets, html=html,
           _parse_dt=datetime.fromisoformat)
exec(compile(ast.Module(body=nodes, type_ignores=[]), "admin_panel.py", "exec"), env)
db.execute("INSERT INTO meeting_requests (telegram_id, meet_url, mode, created_at) VALUES (?, ?, ?, ?)",
           ("42", "https://meet.google.com/abc-defg-hij", "now", "2026-11-29T10:00:00+00:00"))
db.execute("INSERT INTO recordings (telegram_id, meet_url, duration_seconds, created_at) VALUES (?, ?, ?, ?)",
           ("42", "https://meet.google.com/abc-defg-hij", 60, "2026-11-29T10:02:00+00:00"))
db.execute("INSERT INTO meeting_requests (telegram_id, meet_url, mode, created_at) VALUES (?, ?, ?, ?)",
           ("99", "https://meet.google.com/xyz-abcd-efg", "now", "2026-11-29T10:00:00+00:00"))
db.commit()
log = env["record_user_activity"]
log("42", "now", event_key="tg:1:now")
log("42", "now", event_key="tg:1:now")
log("42", "blocked", "join_already_processing", "https://meet.google.com/abc-defg-hij", "<script>", "test:blocked")
log("42", "unknown_input", "private arbitrary text", "https://meet.google.com/abc-defg-hij?token=secret", event_key="test:private")
log("42", "not_allowed", "private text")
rows = env["user_activity_rows"](db, "42")
assert len(rows) == 5
assert {r["kind"] for r in rows} == {"now", "blocked", "unknown_input", "request", "delivered"}
assert len(env["user_activity_rows"](db, "42", 2, 1)) == 2
assert len(env["user_activity_rows"](db, "99")) == 1
rendered = env["render_user_activity"](rows)
assert "1.0 دقیقه" in rendered and "abc-defg-hij" in rendered
assert "xyz-abcd-efg" not in rendered and "private arbitrary text" not in rendered
assert "token=secret" not in rendered and "<script>" not in rendered and "&lt;script&gt;" in rendered
assert "ضبط ناموفق" not in rendered
print("USER_ACTIVITY_TIMELINE_PASS")
