#!/usr/bin/env python3
"""Janji Kayu web server. Standard library only.

    python3 server.py            # listens on 0.0.0.0:8080
    python3 server.py --brief    # write today's morning briefs and exit (for a Sprites automation)

Each browser gets its own sandbox ledger (cookie "jk_ws"), so the public demo
cannot be vandalised: a visitor can only see, change or delete their own jobs.
"""
from __future__ import annotations

import json
import mimetypes
import os
import sys
import threading
import time
import traceback
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))

from janji import agent, connectors, ledger  # noqa: E402
from janji.quote import quote_job  # noqa: E402

STATIC = Path(__file__).resolve().parent / "static"
MAX_BODY = 64 * 1024
INTAKE_PER_HOUR = int(os.environ.get("JANJI_INTAKE_PER_HOUR", "40"))
STARTED = time.time()
_rl_lock = threading.Lock()
_rl: dict = {}


def _allow_intake(ws: str) -> bool:
    now = time.time()
    with _rl_lock:
        hits = [t for t in _rl.get(ws, []) if now - t < 3600]
        if len(hits) >= INTAKE_PER_HOUR:
            _rl[ws] = hits
            return False
        hits.append(now)
        _rl[ws] = hits
        return True


class Handler(BaseHTTPRequestHandler):
    server_version = "JanjiKayu/2.0"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    # ---------- workspace (sandbox) ----------
    def _workspace(self):
        self._set_cookie = None
        cookie = SimpleCookie(self.headers.get("Cookie") or "")
        ws = cookie["jk_ws"].value if "jk_ws" in cookie else None
        owner_key = os.environ.get("JANJI_OWNER_KEY")
        q = parse_qs(urlparse(self.path).query)
        if owner_key and q.get("key", [""])[0] == owner_key:
            ws = ledger.OWNER_WS
            self._set_cookie = ws
        elif ws == ledger.OWNER_WS and not owner_key:
            ws = None
        if not ledger.valid_ws(ws):
            ws = ledger.new_ws_id()
            self._set_cookie = ws
        ledger.use_ws(ws)
        return ws

    def _ensure_seeded(self, ws):
        if ledger.touch_ws(ws):
            agent.seed_samples()

    def _cookie_header(self):
        if not self._set_cookie:
            return
        secure = "; Secure" if (self.headers.get("X-Forwarded-Proto") == "https" or "sprites.app" in (self.headers.get("Host") or "")) else ""
        self.send_header("Set-Cookie", f"jk_ws={self._set_cookie}; Path=/; Max-Age=172800; SameSite=Lax; HttpOnly{secure}")

    def _json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self._cookie_header()
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise ValueError("body too large")
        if n == 0:
            return {}
        return json.loads(self.rfile.read(n).decode("utf-8"))

    def _static(self, path: str):
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        target = (STATIC / rel).resolve()
        if not str(target).startswith(str(STATIC.resolve())) or not target.is_file():
            self.send_error(404)
            return
        data = target.read_bytes()
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text/") or "javascript" in ctype else ""))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self._cookie_header()
        self.end_headers()
        self.wfile.write(data)

    def _status(self):
        d = connectors.discover()
        auto = [e for e in ledger.recent_events(limit=3, kind="automation", ws="*")]
        return {
            "connector": d,
            "sprite": d.get("on_sprite", False),
            "gateway_calls": connectors.recent_calls(10),
            "gateway_stats": connectors.stats(),
            "fx": connectors.fx_rates(),
            "jobs": ledger.count(),
            "workspace": "your own sandbox" if ledger.current_ws() != ledger.OWNER_WS else "workshop (owner)",
            "sandboxes": ledger.workspace_count(),
            "automation_last_run": auto[0]["at"] if auto else None,
            "automation_last_detail": auto[0]["detail"] if auto else None,
            "today": ledger.today_wib().isoformat(),
            "now": ledger.now_wib().isoformat(timespec="seconds"),
            "uptime_s": int(time.time() - STARTED),
            "db": str(ledger.DB_PATH),
        }

    def do_GET(self):
        path = urlparse(self.path).path
        try:
            if path == "/api/health":
                return self._json({"ok": True, "service": "janji-kayu"})
            if not path.startswith("/api/"):
                if path in ("/", "/index.html"):
                    self._workspace()
                else:
                    self._set_cookie = None
                return self._static(path)
            ws = self._workspace()
            self._ensure_seeded(ws)
            if path == "/api/status":
                return self._json(self._status())
            if path == "/api/jobs":
                return self._json({"jobs": ledger.list_jobs()})
            if path.startswith("/api/jobs/"):
                jid = int(path.rsplit("/", 1)[1])
                j = ledger.get_job(jid)
                return self._json(j if j else {"error": "not found"}, 200 if j else 404)
            if path == "/api/brief":
                return self._json(agent.brief_today())
            if path == "/api/samples":
                return self._json({"samples": agent.SAMPLES})
            if path == "/api/pricebook":
                return self._json(agent.pricebook())
            if path == "/api/events":
                return self._json({"events": ledger.recent_events()})
            if path == "/api/fx":
                return self._json(connectors.fx_rates() or {"error": "exchange-rate connector unavailable"})
            return self._json({"error": "not found"}, 404)
        except Exception as e:
            traceback.print_exc()
            return self._json({"error": str(e)}, 500)

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            ws = self._workspace()
            self._ensure_seeded(ws)
            body = self._body()
            if path == "/api/intake":
                msg = str(body.get("message") or "").strip()
                if not msg:
                    return self._json({"error": "message is empty"}, 400)
                if len(msg) > 4000:
                    return self._json({"error": "message is too long (max 4000 characters)"}, 400)
                if not _allow_intake(ws):
                    return self._json({"error": "Too many messages from this browser in the last hour. Try again later."}, 429)
                if body.get("save", True):
                    return self._json(agent.process_and_save(msg))
                return self._json(agent.read_message(msg))
            if path == "/api/reprice-preview":
                job = body.get("job") or {}
                return self._json(quote_job(job, agent.pricebook()))
            if path == "/api/brief/run":
                b = agent.brief_today()
                ledger.log(None, "brief", b["summary"])
                return self._json(b)
            if path == "/api/reset":
                ledger.reset_ws()
                agent.seed_samples()
                return self._json({"ok": True, "jobs": ledger.count()})
            return self._json({"error": "not found"}, 404)
        except Exception as e:
            traceback.print_exc()
            return self._json({"error": str(e)}, 400)

    def do_PATCH(self):
        path = urlparse(self.path).path
        try:
            ws = self._workspace()
            self._ensure_seeded(ws)
            body = self._body()
            if path.startswith("/api/jobs/"):
                jid = int(path.rsplit("/", 1)[1])
                fields = {}
                if "status" in body:
                    if body["status"] not in ledger.STATUSES:
                        return self._json({"error": "unknown status"}, 400)
                    fields["status"] = body["status"]
                for k in ("customer", "follow_up"):
                    if k in body:
                        fields[k] = str(body[k])[:80]
                j = ledger.update_job(jid, **fields)
                return self._json(j if j else {"error": "not found"}, 200 if j else 404)
            if path == "/api/pricebook":
                pb = agent.pricebook()
                for k in ("waste_pct", "labor_hour_rate", "finish_per_m2", "delivery_flat", "margin_pct",
                          "deposit_pct", "quote_valid_days"):
                    if k in body:
                        v = float(body[k])
                        if not (0 <= v <= 1e9):
                            return self._json({"error": f"{k} out of range"}, 400)
                        pb[k] = v
                for w, v in (body.get("woods") or {}).items():
                    if w in pb["woods"]:
                        v = float(v)
                        if not (0 < v <= 1e10):
                            return self._json({"error": f"price for {w} out of range"}, 400)
                        pb["woods"][w]["price_per_m3"] = v
                ledger.set_setting("pricebook", pb)
                for j in ledger.list_jobs():
                    if j["status"] == "draft":
                        agent.reprice(j["id"])
                return self._json(pb)
            return self._json({"error": "not found"}, 404)
        except Exception as e:
            traceback.print_exc()
            return self._json({"error": str(e)}, 400)

    def do_DELETE(self):
        path = urlparse(self.path).path
        try:
            self._workspace()
            if path.startswith("/api/jobs/"):
                jid = int(path.rsplit("/", 1)[1])
                ledger.delete_job(jid)
                return self._json({"ok": True})
            return self._json({"error": "not found"}, 404)
        except Exception as e:
            return self._json({"error": str(e)}, 400)


def main():
    ledger.init()
    if "--brief" in sys.argv:
        out = agent.brief_all_workspaces()
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return
    tok = ledger.use_ws(ledger.OWNER_WS)
    agent.seed_samples()
    ledger._ws.reset(tok)
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8080"))
    httpd = ThreadingHTTPServer((host, port), Handler)
    print(f"Janji Kayu listening on http://{host}:{port}", flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
