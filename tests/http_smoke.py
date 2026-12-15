import json
import sys
import urllib.parse
import urllib.request
import urllib.error

sys.stdout.reconfigure(encoding="utf-8")
BASE = "http://127.0.0.1:8765"


def get(path):
    url = BASE + urllib.parse.quote(path, safe="/?=&%-_.~:")
    try:
        with urllib.request.urlopen(url, timeout=20) as resp:
            body = resp.read().decode("utf-8")
            return resp.status, body
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def post(path, payload):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


for path in ("/api/health", "/api/meta", "/api/cases"):
    status, body = get(path)
    print(path, status, body[:200])

status, body = post("/api/demo/load", {})
print("/api/demo/load", status, body[:200])

status, body = get("/api/cases")
print("/api/cases", status, body[:300])
data = json.loads(body)
case_id = data["items"][0]["id"] if data.get("items") else None
print("case_id", case_id)

for path in (
    f"/api/cases/{case_id}/overview",
    f"/api/analysis/ranking?case_id={case_id}&limit=3",
    f"/api/flows?case_id={case_id}&size=2",
    f"/api/graph?case_id={case_id}&seed=6228480600000001&depth=2",
    f"/api/analysis/trace?case_id={case_id}&seed=6228480600000001&mode=forward&depth=3",
    f"/api/analysis/backflow?case_id={case_id}&seed=6228480600000001&depth=6",
    f"/api/analysis/bridge?case_id={case_id}&min_in=50000",
    f"/api/analysis/frequency?case_id={case_id}&limit=3",
    f"/api/analysis/split?case_id={case_id}&mode=aggregate&min_fanout=5",
    f"/api/analysis/cashmatch?case_id={case_id}&min_amount=5000",
    f"/api/entities?case_id={case_id}&q=赵&kind=account",
):
    status, body = get(path)
    print(path, status, len(body), body[:160].replace("\n", " "))

status, body = post("/api/reports", {"case_id": case_id, "kind": "case", "params": {}})
print("/api/reports", status, body[:160])
status, body = get("/api/reports")
print("/api/reports", status, body[:200])
