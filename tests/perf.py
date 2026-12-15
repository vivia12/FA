"""性能抽查：生成 20 万笔流水，测量各接口耗时。"""
import json
import random
import sys
import time
import urllib.request

sys.path.insert(0, "app")
sys.stdout.reconfigure(encoding="utf-8")

import db  # noqa: E402

db.init_db()

BASE = "http://127.0.0.1:8765"
N = 200_000


def api(path):
    start = time.perf_counter()
    with urllib.request.urlopen(BASE + path, timeout=180) as resp:
        body = resp.read()
    return round((time.perf_counter() - start) * 1000), len(body)


def build_case():
    rnd = random.Random(7)
    case_id = db.execute(
        """INSERT INTO cases(case_no, name, case_type, region, handler, status, remark, created_at, updated_at)
           VALUES(?,?,?,?,?,?,?,?,?)""",
        ("PERF-001", "性能测试案", "刑侦", "测试", "perf", "analyzing", "", db.now(), db.now()),
    )
    accounts = [f"62{rnd.randint(10**12, 10**13 - 1)}" for _ in range(400)]
    names = [f"人员{i}" for i in range(400)]
    rows = []
    base = time.mktime(time.strptime("2026-03-01 00:00:00", "%Y-%m-%d %H:%M:%S"))
    for i in range(N):
        a = rnd.randrange(400)
        b = rnd.randrange(400)
        while b == a:
            b = rnd.randrange(400)
        t = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(base + rnd.randint(0, 60 * 86400)))
        rows.append((case_id, None, t, f"P{i}", round(rnd.uniform(10, 200000), 2), "CNY",
                     names[a], "测试银行", accounts[a], names[b], "测试银行", accounts[b],
                     "转账", "", "", "网银", None, ""))
    conn = db.connect()
    with conn:
        for i in range(0, len(rows), 5000):
            conn.executemany(
                """INSERT INTO flows(case_id, batch_id, tx_time, serial_no, amount, currency,
                     payer_name, payer_bank, payer_account, payee_name, payee_bank, payee_account,
                     summary, dc_flag, direction, channel, balance, remark)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                rows[i:i + 5000],
            )
    print("inserted", len(rows), "flows, case", case_id)
    return case_id, accounts[0]


case_id, seed = build_case()
checks = [
    ("overview", f"/api/cases/{case_id}/overview"),
    ("flows p1", f"/api/flows?case_id={case_id}&size=50"),
    ("flows filter", f"/api/flows?case_id={case_id}&min_amount=100000&size=50"),
    ("graph d2", f"/api/graph?case_id={case_id}&seed={seed}&depth=2"),
    ("ranking", f"/api/analysis/ranking?case_id={case_id}&limit=50"),
    ("frequency", f"/api/analysis/frequency?case_id={case_id}&limit=50"),
    ("bridge", f"/api/analysis/bridge?case_id={case_id}&min_in=50000"),
    ("trace", f"/api/analysis/trace?case_id={case_id}&seed={seed}&depth=3"),
    ("backflow", f"/api/analysis/backflow?case_id={case_id}&seed={seed}&depth=5"),
    ("cashmatch", f"/api/analysis/cashmatch?case_id={case_id}&min_amount=100000"),
    ("split", f"/api/analysis/split?case_id={case_id}&min_fanout=5"),
]
for label, path in checks:
    ms, size = api(path)
    print(f"{label:14s} {ms:6d} ms  {size/1024:8.1f} KB")

start = time.perf_counter()
req = urllib.request.Request(f"{BASE}/api/cases/{case_id}", method="DELETE")
urllib.request.urlopen(req, timeout=120)
print("cleanup", round((time.perf_counter() - start) * 1000), "ms")
