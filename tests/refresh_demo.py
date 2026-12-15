"""刷新演示数据并生成一份最新报告（用于截图/验收）。"""
import json
import sys
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")
BASE = "http://127.0.0.1:8765"


def post(path, payload):
    req = urllib.request.Request(BASE + path, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=180) as resp:
        return json.loads(resp.read().decode("utf-8"))


demo = post("/api/demo/load", {"force": True})
print("demo:", demo)
report = post("/api/reports", {"case_id": demo["case_id"], "kind": "case", "params": {}})
print("report id:", report["id"], report["item"]["title"])
trace = post("/api/reports", {"case_id": demo["case_id"], "kind": "backflow",
                              "params": {"subject": demo["seed_account"], "depth": 6, "window_days": 60}})
print("backflow report:", trace["id"], trace["item"]["summary"][:80])
