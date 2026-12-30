"""Send messy order chats to the live demo and report what the model's second opinion added.
python3 tools/live_eval.py https://janji-kayu-casxz.sprites.app"""
import http.cookiejar, json, sys, time, urllib.request
sys.path.insert(0, ".")
from tests.test_janji import MESSY  # noqa
URL = sys.argv[1]
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
def call(m, p, b=None):
    r = urllib.request.Request(URL + p, method=m, data=json.dumps(b).encode() if b is not None else None, headers={"Content-Type": "application/json"})
    return json.loads(op.open(r, timeout=60).read())
call("GET", "/api/jobs")
ids = []
for msg, exp in MESSY[: int(sys.argv[2]) if len(sys.argv) > 2 else len(MESSY)]:
    r = call("POST", "/api/intake", {"message": msg})
    ids.append((r["saved"]["id"], msg))
    time.sleep(1)
deadline = time.time() + 240
done = {}
while time.time() < deadline and len(done) < len(ids):
    for jid, msg in ids:
        if jid in done: continue
        j = call("GET", f"/api/jobs/{jid}")
        if j["second_opinion"]["state"] != "pending":
            done[jid] = j
    time.sleep(4)
for jid, msg in ids:
    j = done.get(jid)
    if not j:
        print("PENDING", msg[:50]); continue
    so = j["second_opinion"]
    print("MSG", msg[:60])
    print("  state", so.get("state"), so.get("model"), so.get("ms"), "agree", so.get("agree"), "added", so.get("added"), "dis", so.get("disagree"), "rej", [(x["field"], x["reason"][:40]) for x in so.get("rejected", [])], so.get("detail", "")[:150])
