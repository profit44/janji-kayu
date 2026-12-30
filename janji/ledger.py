"""Promise ledger: jobs, quotes and follow-ups stored in SQLite on the Sprite's disk.

Every visitor of the public demo gets a private sandbox ("workspace"), chosen by
a cookie, so nobody can delete or re-price somebody else's jobs. The maker's own
ledger is the workspace called "workshop". Sandboxes that nobody has opened for
48 hours are cleaned up.
"""
from __future__ import annotations

import contextvars
import datetime as dt
import json
import os
import re
import secrets
import sqlite3
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.environ.get("JANJI_DB", ROOT / "data" / "janji.sqlite3"))
WIB = dt.timezone(dt.timedelta(hours=7))

STATUSES = ["draft", "quoted", "approved", "in_progress", "delivered", "paid", "lost"]
OWNER_WS = "workshop"
WS_RE = re.compile(r"^(workshop|v[a-z0-9]{15})$")

_lock = threading.Lock()
_ws: contextvars.ContextVar[str] = contextvars.ContextVar("ws", default=OWNER_WS)


def now_wib() -> dt.datetime:
    return dt.datetime.now(WIB)


def today_wib() -> dt.date:
    return now_wib().date()


def current_ws() -> str:
    return _ws.get()


def use_ws(ws: str):
    return _ws.set(ws)


def new_ws_id() -> str:
    return "v" + secrets.token_hex(8)[:15]


def valid_ws(ws: str | None) -> bool:
    return bool(ws) and bool(WS_RE.match(ws))


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


def _cols(c, table):
    return {r["name"] for r in c.execute(f"PRAGMA table_info({table})").fetchall()}


def init() -> None:
    with _lock, connect() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                customer TEXT,
                message TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'draft',
                reader TEXT,
                job_json TEXT NOT NULL,
                evidence_json TEXT NOT NULL,
                rejected_json TEXT NOT NULL,
                quote_json TEXT NOT NULL,
                reply_id TEXT,
                reply_en TEXT,
                deadline TEXT,
                follow_up TEXT,
                is_sample INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id INTEGER,
                at TEXT NOT NULL,
                kind TEXT NOT NULL,
                detail TEXT
            );
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS briefs (
                day TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                brief_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS workspaces (
                ws TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                last_seen TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS model_cache (
                key TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                value TEXT NOT NULL
            );
            """
        )
        if "ws" not in _cols(c, "jobs"):
            c.execute("ALTER TABLE jobs ADD COLUMN ws TEXT NOT NULL DEFAULT 'workshop'")
        if "model_json" not in _cols(c, "jobs"):
            c.execute("ALTER TABLE jobs ADD COLUMN model_json TEXT")
        if "num" not in _cols(c, "jobs"):
            c.execute("ALTER TABLE jobs ADD COLUMN num INTEGER")
        if "ws" not in _cols(c, "events"):
            c.execute("ALTER TABLE events ADD COLUMN ws TEXT NOT NULL DEFAULT 'workshop'")
        c.execute("CREATE INDEX IF NOT EXISTS jobs_ws ON jobs(ws, id)")
        c.execute("CREATE INDEX IF NOT EXISTS events_ws ON events(ws, id)")
        c.execute("INSERT OR IGNORE INTO workspaces (ws, created_at, last_seen) VALUES (?,?,?)",
                  (OWNER_WS, now_wib().isoformat(timespec="seconds"), now_wib().isoformat(timespec="seconds")))


# ---------------------------------------------------------------- workspaces

def touch_ws(ws: str) -> bool:
    """Record a visit. Returns True when the workspace is new (so the caller can seed it)."""
    ts = now_wib().isoformat(timespec="seconds")
    with _lock, connect() as c:
        r = c.execute("SELECT ws FROM workspaces WHERE ws=?", (ws,)).fetchone()
        if r:
            c.execute("UPDATE workspaces SET last_seen=? WHERE ws=?", (ts, ws))
            return False
        c.execute("INSERT INTO workspaces (ws, created_at, last_seen) VALUES (?,?,?)", (ws, ts, ts))
        return True


def active_workspaces(hours: int = 48) -> list[str]:
    cut = (now_wib() - dt.timedelta(hours=hours)).isoformat(timespec="seconds")
    with connect() as c:
        return [r["ws"] for r in c.execute("SELECT ws FROM workspaces WHERE last_seen>=? OR ws=?", (cut, OWNER_WS))]


def purge_workspaces(hours: int = 48, keep_max: int = 400) -> int:
    """Delete visitor sandboxes nobody opened for a while (never the maker's own)."""
    cut = (now_wib() - dt.timedelta(hours=hours)).isoformat(timespec="seconds")
    with _lock, connect() as c:
        old = [r["ws"] for r in c.execute("SELECT ws FROM workspaces WHERE ws<>? AND last_seen<?", (OWNER_WS, cut))]
        extra = [r["ws"] for r in c.execute(
            "SELECT ws FROM workspaces WHERE ws<>? ORDER BY last_seen DESC LIMIT -1 OFFSET ?", (OWNER_WS, keep_max))]
        gone = sorted(set(old) | set(extra))
        for ws in gone:
            _wipe(c, ws)
            c.execute("DELETE FROM workspaces WHERE ws=?", (ws,))
    return len(gone)


def _wipe(c, ws):
    c.execute("DELETE FROM jobs WHERE ws=?", (ws,))
    c.execute("DELETE FROM events WHERE ws=?", (ws,))
    c.execute("DELETE FROM settings WHERE key LIKE ?", (ws + ":%",))
    c.execute("DELETE FROM briefs WHERE day LIKE ?", (ws + ":%",))


def reset_ws(ws: str | None = None) -> None:
    ws = ws or current_ws()
    with _lock, connect() as c:
        _wipe(c, ws)


def workspace_count() -> int:
    with connect() as c:
        return c.execute("SELECT COUNT(*) FROM workspaces").fetchone()[0]


# ---------------------------------------------------------------- events

def log(job_id, kind, detail="", ws: str | None = None):
    with _lock, connect() as c:
        c.execute("INSERT INTO events (job_id, at, kind, detail, ws) VALUES (?,?,?,?,?)",
                  (job_id, now_wib().isoformat(timespec="seconds"), kind, detail, ws or current_ws()))


def recent_events(limit=30, kind: str | None = None, ws: str | None = None) -> list[dict]:
    q, args = "SELECT * FROM events WHERE ws=?", [ws or current_ws()]
    if kind:
        q += " AND kind=?"
        args.append(kind)
    q += " ORDER BY id DESC LIMIT ?"
    args.append(limit)
    with connect() as c:
        return [dict(r) for r in c.execute(q, args).fetchall()]


# ---------------------------------------------------------------- jobs

def _row(r: sqlite3.Row) -> dict:
    d = dict(r)
    d["job"] = json.loads(d.pop("job_json"))
    d["evidence"] = json.loads(d.pop("evidence_json"))
    d["rejected"] = json.loads(d.pop("rejected_json"))
    d["quote"] = json.loads(d.pop("quote_json"))
    d["second_opinion"] = json.loads(d.pop("model_json") or "null") or {"state": "off"}
    if d.get("num") is None:
        d["num"] = d["id"]
    return d


def create_job(message, customer, reader, job, evidence, rejected, quote, reply_id, reply_en, is_sample=False) -> dict:
    ts = now_wib().isoformat(timespec="seconds")
    deadline = job.get("deadline")
    follow = (today_wib() + dt.timedelta(days=2)).isoformat()
    ws = current_ws()
    with _lock, connect() as c:
        num = (c.execute("SELECT COALESCE(MAX(num), 0) FROM jobs WHERE ws=?", (ws,)).fetchone()[0] or 0) + 1
        cur = c.execute(
            """INSERT INTO jobs (created_at, updated_at, customer, message, status, reader, job_json, evidence_json,
               rejected_json, quote_json, reply_id, reply_en, deadline, follow_up, is_sample, ws, num)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (ts, ts, customer, message, "draft", reader, json.dumps(job), json.dumps(evidence),
             json.dumps(rejected), json.dumps(quote), reply_id, reply_en, deadline, follow, int(is_sample), ws, num))
        jid = cur.lastrowid
    log(jid, "created", f"read by {reader}")
    return get_job(jid)


def get_job(jid: int) -> dict | None:
    with connect() as c:
        r = c.execute("SELECT * FROM jobs WHERE id=? AND ws=?", (jid, current_ws())).fetchone()
    return _row(r) if r else None


def list_jobs() -> list[dict]:
    with connect() as c:
        rows = c.execute("SELECT * FROM jobs WHERE ws=? ORDER BY id DESC", (current_ws(),)).fetchall()
    return [_row(r) for r in rows]


def update_job(jid: int, **fields) -> dict | None:
    allowed = {"status", "customer", "follow_up", "deadline", "reply_id", "reply_en", "quote_json", "job_json",
               "model_json", "evidence_json", "rejected_json", "reader"}
    sets, vals = [], []
    for k, v in fields.items():
        if k in allowed:
            sets.append(f"{k}=?")
            vals.append(v)
    if not sets:
        return get_job(jid)
    sets.append("updated_at=?")
    vals.append(now_wib().isoformat(timespec="seconds"))
    vals += [jid, current_ws()]
    with _lock, connect() as c:
        c.execute(f"UPDATE jobs SET {', '.join(sets)} WHERE id=? AND ws=?", vals)
    if "status" in fields:
        log(jid, "status", str(fields["status"]))
    return get_job(jid)


def delete_job(jid: int) -> None:
    with _lock, connect() as c:
        c.execute("DELETE FROM jobs WHERE id=? AND ws=?", (jid, current_ws()))
    log(jid, "deleted")


def count() -> int:
    with connect() as c:
        return c.execute("SELECT COUNT(*) FROM jobs WHERE ws=?", (current_ws(),)).fetchone()[0]


# ---------------------------------------------------------------- settings, briefs, cache

def _skey(key: str, scoped: bool) -> str:
    return f"{current_ws()}:{key}" if scoped else f"global:{key}"


def get_setting(key: str, default=None, scoped: bool = True):
    with connect() as c:
        r = c.execute("SELECT value FROM settings WHERE key=?", (_skey(key, scoped),)).fetchone()
    return json.loads(r["value"]) if r else default


def set_setting(key: str, value, scoped: bool = True) -> None:
    with _lock, connect() as c:
        c.execute("INSERT INTO settings (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                  (_skey(key, scoped), json.dumps(value)))


def save_brief(day: str, brief: dict, ws: str | None = None) -> None:
    key = f"{ws or current_ws()}:{day}"
    with _lock, connect() as c:
        c.execute("INSERT INTO briefs (day, created_at, brief_json) VALUES (?,?,?) ON CONFLICT(day) DO UPDATE SET brief_json=excluded.brief_json, created_at=excluded.created_at",
                  (key, now_wib().isoformat(timespec="seconds"), json.dumps(brief)))


def get_brief(day: str, ws: str | None = None) -> dict | None:
    with connect() as c:
        r = c.execute("SELECT created_at, brief_json FROM briefs WHERE day=?", (f"{ws or current_ws()}:{day}",)).fetchone()
    if not r:
        return None
    b = json.loads(r["brief_json"])
    b["written_at"] = r["created_at"]
    return b


def cache_get(key: str):
    with connect() as c:
        r = c.execute("SELECT value FROM model_cache WHERE key=?", (key,)).fetchone()
    return json.loads(r["value"]) if r else None


def cache_put(key: str, value) -> None:
    with _lock, connect() as c:
        c.execute("INSERT OR REPLACE INTO model_cache (key, created_at, value) VALUES (?,?,?)",
                  (key, now_wib().isoformat(timespec="seconds"), json.dumps(value)))
