#!/usr/bin/env python3
"""Local stand-in for the Sprites connector gateway, for tests and local demos.

    python3 tools/mock_gateway.py 9090

Serves GET /v1/gateway/list, POST /v1/gateway/openrouter/conn_mock/api/v1/chat/completions
and GET /v1/gateway/custom_api/conn_fx/v1/latest (exchange rates).
The fake model answers with quotes copied from the message, plus (when the message
contains the word "sonokeling-test") one invented fact to show the checker rejecting it.
"""
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, ".")
from janji import extract  # noqa: E402

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 9090


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("x-sprites-request-id", "mockreq123")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path.startswith("/v1/gateway/list"):
            return self._send({"connections": [
                {"provider": "openrouter", "id": "conn_mock",
                 "gateway_base_url": f"http://127.0.0.1:{PORT}/v1/gateway/openrouter/conn_mock"},
                {"provider": "custom_api", "id": "conn_fx", "display_name": "frankfurter-fx",
                 "upstream_host": "api.frankfurter.dev",
                 "gateway_base_url": f"http://127.0.0.1:{PORT}/v1/gateway/custom_api/conn_fx"}],
                "available": [], "restricted": []})
        if self.path.startswith("/v1/gateway/custom_api/conn_fx/v1/latest"):
            return self._send({"amount": 1.0, "base": "IDR", "date": "2026-12-29",
                               "rates": {"USD": 0.00005, "SGD": 0.00007, "EUR": 0.00005, "AUD": 0.00008,
                                         "GBP": 0.00004, "JPY": 0.0088, "MYR": 0.00024}})
        self._send({"error": "not found"}, 404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        if "Authorization" in self.headers:
            return self._send({"error": "client sent an Authorization header"}, 400)
        if not self.path.endswith("/v1/chat/completions") or self.path.endswith("/api/v1/chat/completions"):
            return self._send({"error": "bad path " + self.path}, 404)
        user = body["messages"][-1]["content"]
        m = re.search(r"<<<\n(.*)\n>>>", user, flags=re.S)
        msg = m.group(1) if m else user
        import datetime as dt
        proposal = extract.local_extract(msg, dt.date(2026, 12, 30))
        if "sonokeling-test" in msg and proposal.get("items"):
            proposal["items"][0]["wood"] = {"value": "sonokeling", "quote": "kayu sonokeling"}
        content = "```json\n" + json.dumps(proposal, ensure_ascii=False) + "\n```"
        self._send({"model": body.get("model"), "choices": [{"message": {"role": "assistant", "content": content}}],
                    "usage": {"total_tokens": 100}})


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
