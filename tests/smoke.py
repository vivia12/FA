"""后端冒烟测试：建库 → 载入演示案件 → 逐项调用分析算法。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

import db  # noqa: E402

db.init_db()
from services import analytics, cases, demo, reports  # noqa: E402


def show(title, data, limit=600):
    text = json.dumps(data, ensure_ascii=False, default=str)
    print(f"\n===== {title} =====")
    print(text[:limit] + ("..." if len(text) > limit else ""))


res = demo.ensure_demo_case(force=True)
print("demo:", res)
case_id = res["case_id"]
seed = res["seed_account"]

ov = cases.overview_data(case_id)
show("overview.metrics", ov["metrics"])
print("daily days:", len(ov["daily"]), "top_out:", ov["top_out"][:3])

g = analytics.build_graph(case_id, seed, depth=2)
print("\ngraph nodes:", len(g["nodes"]), "edges:", len(g["edges"]))
levels = {}
for n in g["nodes"]:
    levels[n["level"]] = levels.get(n["level"], 0) + 1
print("levels:", levels)

t = analytics.trace(case_id, seed, "forward", 3, 72)
print("\ntrace forward layers:", [(l["level"], len(l["nodes"])) for l in t["layers"]])
print("trace edges:", len(t["edges"]))
for e in t["edges"][:5]:
    print("  ", e["level"], e["source"], "->", e["target"], e["amount"])

tb = analytics.trace(case_id, seed, "backward", 3, 720)
print("\ntrace backward layers:", [(l["level"], len(l["nodes"])) for l in tb["layers"]])

bf = analytics.backflow(case_id, seed, depth=5, window_days=60)
print("\nbackflow paths:", bf["stats"])
for p in bf["paths"][:3]:
    print("  ", p["path_label"], p["amount"])

br = analytics.bridge(case_id, min_in=50000, limit=5)
print("\nbridge total:", br["total"])
for x in br["items"][:5]:
    print("  ", x["name"], x["account"], x["in_amount"], x["out_amount"], x["keep_ratio"], x["score"])

fq = analytics.frequency(case_id, "amount", 6)
print("\nfrequency thresholds:", fq["thresholds"])
for x in fq["items"][:4]:
    print("  ", x["name"], x["count"], x["total"], x["tags"])

sp = analytics.split_aggregate(case_id, "split", 7, 5, 1000, 5)
print("\nsplit total:", sp["total"])
for x in sp["items"][:3]:
    print("  ", x["name"], x["hub"], x["peer_count"], x["total"])

ag = analytics.split_aggregate(case_id, "aggregate", 7, 5, 1000, 5)
print("aggregate total:", ag["total"])
for x in ag["items"][:3]:
    print("  ", x["name"], x["hub"], x["peer_count"], x["total"])

cm = analytics.cash_match(case_id, 72, 0.05, 5000, 5)
print("\ncashmatch total:", cm["total"])
for x in cm["items"][:3]:
    print("  ", x["name_a"], "<->", x["name_b"], x["out_amount"], x["in_amount"], x["hours"])

prof = analytics.account_profile(case_id, seed)
print("\nprofile:", {k: prof[k] for k in ("name", "in_amount", "out_amount", "net_amount", "in_count", "out_count")})

rep = reports.generate(case_id, "case", {"subject": seed})
print("\nreport:", rep["title"], "sections:", len(rep["sections"]))
print("summary:", rep["summary"][:100])
html = reports.render_html({"title": rep["title"], "content_json": json.dumps(rep, ensure_ascii=False)})
print("html bytes:", len(html))
print("\nALL OK")
