"""Talk to outside services through Sprites connectors.

On a Sprites 2 Sprite the gateway lives at http://sprite.internal/v1/gateway/...
and identifies the calling Sprite itself, so no API key is ever stored or sent
by this program. Discovery:

    GET http://sprite.internal/v1/gateway/list

returns the connectors this Sprite may use, each with a gateway_base_url.
Janji Kayu uses two kinds:

* a model connector (managed OpenRouter, or OpenAI/Anthropic/Gemini...) to read messages;
* an exchange-rate connector (a Custom API connector named "frankfurter-fx", which wraps
  the European Central Bank reference rates) to price export orders in the buyer's currency.

Every gateway call is logged (time, connector, path, status, latency and the
gateway's x-sprites-request-id), and the UI shows that log as live proof.

Environment overrides (for local development and tests):
    JANJI_GATEWAY_LIST   full URL of the list endpoint
    JANJI_MODEL          model name (default: a small inexpensive model)
    JANJI_DISABLE_MODEL  if set, never call a model (local reader only)
"""
from __future__ import annotations

import collections
import json
import os
import threading
import time
import urllib.error
import urllib.request

LIST_URLS = [
    "http://sprite.internal/v1/gateway/list",
    "https://api.sprites.dev/v1/gateway/list",  # Sprites 1
]
# Free OpenRouter models first (the managed connector bills the Fly org; free models cost nothing),
# with OpenRouter's own fallback routing across them.
DEFAULT_MODEL = os.environ.get("JANJI_MODEL", "google/gemma-4-31b-it:free")
# Free models get rate-limited upstream a lot, so the agent walks this list in order,
# skips any model that 429'd in the last few minutes, and remembers which one answered.
FALLBACK_MODELS = [m for m in os.environ.get(
    "JANJI_MODELS",
    "google/gemma-4-31b-it:free,nvidia/nemotron-3-ultra-550b-a55b:free,particle-ai/particle-1:free,"
    "z-ai/glm-5.3:free,google/gemma-4-26b-a4b-it:free,prime-intellect/intellect-4:free,openrouter/free").split(",") if m]
_cooldown: dict[str, float] = {}
_last_good = {"model": None}
_chat_lock = threading.Lock()
PREFERRED = ["openrouter", "openai", "anthropic", "gemini", "deepinfra", "together_ai", "groq"]
FX_SYMBOLS = ["USD", "EUR", "SGD", "AUD", "GBP", "JPY", "MYR"]

_cache: dict = {"at": 0.0, "result": None}
_fx_cache: dict = {"at": 0.0, "rates": None}
_calls: collections.deque = collections.deque(maxlen=40)
_calls_lock = threading.Lock()
_stats = {"model_calls": 0, "fx_calls": 0, "since": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


def _record(kind: str, provider: str, conn_id: str | None, path: str, status, ms: int, request_id: str | None, note=""):
    entry = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "kind": kind, "provider": provider,
             "connection_id": conn_id, "path": path, "status": status, "ms": ms,
             "request_id": request_id, "note": note}
    with _calls_lock:
        _calls.appendleft(entry)
        _stats["model_calls" if kind == "model" else "fx_calls"] += 1
    try:  # persist so the proof survives the Sprite sleeping
        from . import ledger
        ledger.log(None, "gateway", json.dumps(entry), ws="*")
    except Exception:
        pass


def recent_calls(limit: int = 12) -> list[dict]:
    try:
        from . import ledger
        rows = ledger.recent_events(limit=limit, kind="gateway", ws="*")
        return [json.loads(r["detail"]) for r in rows]
    except Exception:
        with _calls_lock:
            return list(_calls)[:limit]


def _get(url: str, timeout: float = 4.0):
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _provider_of(c: dict) -> str:
    for k in ("provider", "provider_name", "type", "name"):
        v = c.get(k)
        if isinstance(v, str) and v:
            return v.lower()
    return ""


def _is_fx(c: dict) -> bool:
    if os.environ.get("JANJI_FX_CONNECTOR") and (c.get("id") == os.environ["JANJI_FX_CONNECTOR"]):
        return True
    host = str(c.get("upstream_host") or (c.get("provider_info") or {}).get("base_api_url") or c.get("base_api_url") or "")
    name = str(c.get("provider_account_name") or c.get("display_name") or "")
    return "frankfurter" in host or "frankfurter" in name or name == "fx"


def discover(force: bool = False) -> dict:
    """Find usable connectors. Cached for 60 s."""
    if not force and _cache["result"] is not None and time.time() - _cache["at"] < 60:
        return _cache["result"]
    result = {"connected": False, "provider": None, "gateway_base_url": None, "connection_id": None,
              "fx": {"connected": False}, "connections": [], "restricted": [],
              "checked": [], "available_count": 0, "error": None, "on_sprite": False}
    urls = [os.environ["JANJI_GATEWAY_LIST"]] if os.environ.get("JANJI_GATEWAY_LIST") else LIST_URLS
    for url in urls:
        try:
            data = _get(url)
        except Exception as e:  # not on a sprite, or gateway unreachable
            result["checked"].append({"url": url, "ok": False, "error": type(e).__name__})
            continue
        result["checked"].append({"url": url, "ok": True})
        result["on_sprite"] = True
        conns = data.get("connections") or data.get("connectors") or []
        if isinstance(conns, dict):
            conns = list(conns.values())
        result["available_count"] = len(data.get("available") or [])
        result["restricted"] = [_provider_of(c) for c in (data.get("restricted") or []) if isinstance(c, dict)]
        usable = [c for c in conns if isinstance(c, dict) and c.get("gateway_base_url")]
        result["connections"] = [{"provider": _provider_of(c), "id": c.get("id"),
                                  "name": c.get("display_name") or c.get("provider_account_name"),
                                  "upstream_host": c.get("upstream_host"),
                                  "gateway_base_url": c["gateway_base_url"]} for c in usable]
        for c in usable:
            if _is_fx(c):
                result["fx"] = {"connected": True, "connection_id": c.get("id"),
                                "gateway_base_url": c["gateway_base_url"].rstrip("/"),
                                "upstream_host": c.get("upstream_host") or "api.frankfurter.dev",
                                "name": c.get("display_name") or c.get("provider_account_name")}
                break
        models = [c for c in usable if _provider_of(c) in PREFERRED]
        models.sort(key=lambda c: PREFERRED.index(_provider_of(c)))
        if models and not os.environ.get("JANJI_DISABLE_MODEL"):
            c = models[0]
            result.update(connected=True, provider=_provider_of(c), gateway_base_url=c["gateway_base_url"].rstrip("/"),
                          connection_id=c.get("id") or c.get("connection_id"))
        elif os.environ.get("JANJI_DISABLE_MODEL"):
            result["error"] = "model disabled by JANJI_DISABLE_MODEL"
        else:
            result["error"] = "no model connector granted to this Sprite"
        break
    if not result["on_sprite"] and not result["error"]:
        result["error"] = "Sprites gateway not reachable (not running on a Sprite?)"
    _cache.update(at=time.time(), result=result)
    return result


def _chat_path(provider: str) -> str:
    if provider == "anthropic":
        return "/v1/messages"
    if provider == "openai":
        return "/v1/chat/completions"
    if provider == "gemini":
        return "/v1beta/openai/chat/completions"
    return "/v1/chat/completions"  # OpenRouter (the gateway base already ends in /api)


def chat(messages: list[dict], max_tokens: int = 4000, timeout: float = 75.0, budget_s: float = 150.0) -> dict:
    """Call the model through the connector, falling back across free models on 429/404/5xx/empty replies.
    Returns {ok, text, provider, model, ms, error, request_id, tried}."""
    d = discover()
    if not d["connected"]:
        return {"ok": False, "error": d["error"], "provider": None}
    if d["provider"] != "openrouter" or os.environ.get("JANJI_MODEL"):
        return _chat_once(d, messages, max_tokens, timeout, None)
    with _chat_lock:  # one model call at a time keeps us under the free per-minute limit
        t0 = time.time()
        now = time.time()
        order = [m for m in FALLBACK_MODELS if _cooldown.get(m, 0) < now]
        if _last_good["model"] in order:
            order.remove(_last_good["model"])
            order.insert(0, _last_good["model"])
        if not order:
            order = FALLBACK_MODELS[-1:]
        tried, last = [], None
        for m in order:
            if time.time() - t0 > budget_s:
                break
            left = max(15.0, min(timeout, budget_s - (time.time() - t0)))
            res = _chat_once(d, messages, max_tokens, left, m)
            tried.append(m)
            if res["ok"]:
                _last_good["model"] = m
                res["tried"] = tried
                res["ms"] = int((time.time() - t0) * 1000)
                return res
            last = res
            err = str(res.get("error", ""))
            _cooldown[m] = time.time() + (180 if "429" in err else 600)
            if _last_good["model"] == m:
                _last_good["model"] = None
        last = last or {"ok": False, "provider": "openrouter", "error": "all free models cooling down"}
        last["tried"] = tried
        return last


def _chat_once(d: dict, messages: list[dict], max_tokens: int, timeout: float, model_override: str | None) -> dict:
    provider = d["provider"]
    path = _chat_path(provider)
    url = d["gateway_base_url"] + path
    model = model_override or DEFAULT_MODEL
    if provider == "anthropic":
        body = {"model": os.environ.get("JANJI_MODEL", "claude-3-5-haiku-latest"), "max_tokens": max_tokens,
                "system": next((m["content"] for m in messages if m["role"] == "system"), ""),
                "messages": [m for m in messages if m["role"] != "system"]}
    else:
        if provider == "openai":
            model = os.environ.get("JANJI_MODEL", "gpt-4o-mini")
        elif provider == "gemini":
            model = os.environ.get("JANJI_MODEL", "gemini-2.5-flash-lite")
        body = {"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": 0}
        if provider == "openrouter":
            body["reasoning"] = {"exclude": True}
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    rid = None
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            rid = r.headers.get("x-sprites-request-id")
            data = json.loads(r.read().decode("utf-8"))
            status = r.status
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "replace")[:300]
        except Exception:
            pass
        ms = int((time.time() - t0) * 1000)
        _record("model", provider, d.get("connection_id"), path, e.code, ms, e.headers.get("x-sprites-request-id"), detail[:120])
        return {"ok": False, "provider": provider, "error": f"gateway HTTP {e.code}: {detail}", "ms": ms}
    except Exception as e:
        ms = int((time.time() - t0) * 1000)
        _record("model", provider, d.get("connection_id"), path, type(e).__name__, ms, None)
        return {"ok": False, "provider": provider, "error": f"{type(e).__name__}: {e}", "ms": ms}
    ms = int((time.time() - t0) * 1000)
    text = ""
    if provider == "anthropic":
        text = "".join(b.get("text", "") for b in data.get("content", []) if isinstance(b, dict))
    else:
        try:
            text = data["choices"][0]["message"]["content"] or ""
        except Exception:
            text = ""
    _record("model", provider, d.get("connection_id"), path, status, ms, rid, data.get("model", model))
    return {"ok": bool(text), "text": text, "provider": provider, "model": data.get("model", model),
            "usage": data.get("usage"), "ms": ms, "request_id": rid,
            "error": None if text else "empty model reply"}


def fx_rates(force: bool = False, timeout: float = 8.0) -> dict | None:
    """IDR exchange rates (ECB reference) through the exchange-rate connector. Cached for 6 hours."""
    if not force and _fx_cache["rates"] and time.time() - _fx_cache["at"] < 6 * 3600:
        return _fx_cache["rates"]
    d = discover()
    fx = d.get("fx") or {}
    if not fx.get("connected"):
        return _fx_cache["rates"]
    path = "/v1/latest?base=IDR&symbols=" + ",".join(FX_SYMBOLS)
    t0 = time.time()
    try:
        req = urllib.request.Request(fx["gateway_base_url"] + path, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            rid = r.headers.get("x-sprites-request-id")
            data = json.loads(r.read().decode("utf-8"))
            status = r.status
    except urllib.error.HTTPError as e:
        _record("fx", "custom_api", fx.get("connection_id"), path, e.code, int((time.time() - t0) * 1000),
                e.headers.get("x-sprites-request-id"))
        return _fx_cache["rates"]
    except Exception as e:
        _record("fx", "custom_api", fx.get("connection_id"), path, type(e).__name__, int((time.time() - t0) * 1000), None)
        return _fx_cache["rates"]
    ms = int((time.time() - t0) * 1000)
    _record("fx", "custom_api", fx.get("connection_id"), path, status, ms, rid, f"ECB rates of {data.get('date')}")
    rates = {"base": "IDR", "date": data.get("date"), "rates": data.get("rates") or {},
             "source": "European Central Bank reference rates via the Sprites connector " + str(fx.get("connection_id")),
             "request_id": rid, "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    _fx_cache.update(at=time.time(), rates=rates)
    return rates


def fx_for(currency: str | None) -> dict | None:
    if not currency or currency == "IDR":
        return None
    r = fx_rates()
    if not r or currency not in r["rates"]:
        return None
    return {"currency": currency, "rate": r["rates"][currency], "date": r["date"], "source": r["source"],
            "request_id": r.get("request_id")}


def stats() -> dict:
    with _calls_lock:
        return dict(_stats)
