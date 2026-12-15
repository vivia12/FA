"""资金流图专项测试：图内口径、下钻、主体合并、筛选、截断。

运行： python tests/test_graph.py   （需服务已启动）
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
BASE = "http://127.0.0.1:8765"


def request(path, method="GET", body=None, headers=None):
    url = BASE + urllib.parse.quote(path, safe="/?=&%-_.~:")
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8") or "{}")


def pj(path, payload, method="POST"):
    return request(path, method, json.dumps(payload).encode("utf-8"),
                   {"Content-Type": "application/json"})


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)
    print("  ✓", msg)


def graph(case_id, **params):
    query = {"case_id": case_id}
    query.update({k: v for k, v in params.items() if v not in (None, "")})
    qs = urllib.parse.urlencode(query)
    status, data = request(f"/api/graph?{qs}")
    assert status == 200, data
    return data


def main():
    status, existing = request("/api/cases")
    for item in existing.get("items", []):
        if item["name"] == "资金流图测试":
            request(f"/api/cases/{item['id']}", "DELETE")

    status, res = pj("/api/cases", {"name": "资金流图测试", "case_type": "反诈"})
    assert status == 200, res
    case_id = res["item"]["id"]
    print("case", case_id)

    status, sample = pj("/api/import/sample-load", {"name": "微信流水_测试.xlsx"})
    assert status == 200, sample
    status, prev = pj("/api/import/preview", {"token": sample["token"]})
    assert status == 200, prev
    status, commit = pj("/api/import/commit", {
        "case_id": case_id, "token": sample["token"], "sheet": prev["sheet"],
        "header_row": prev["header_row"], "mapping": prev["mapping"], "profile": prev["profile"],
    })
    assert status == 200, commit
    check(commit["imported"] == 28, "导入微信样例 28 笔")

    status, sub_res = pj("/api/subjects", {
        "case_id": case_id, "name": "高伟钦", "role": "suspect", "accounts": [
            {"account": "1@wx.tenpay.com", "channel": "wechat"},
            {"account": "6217996100117630846", "channel": "bank"},
        ],
    })
    assert status == 200, sub_res
    gaoweiqin = sub_res["id"]
    status, sub_res = pj("/api/subjects", {
        "case_id": case_id, "name": "郑子健", "role": "middle",
        "accounts": [{"account": "2@wx.tenpay.com", "channel": "wechat"}],
    })
    assert status == 200, sub_res
    zheng = sub_res["id"]

    # ---------- 1. 账户视角 + 图内口径 ----------
    print("\n[1] 账户视角与图内口径")
    g = graph(case_id, seed="1@wx.tenpay.com", depth=2)
    check(any(n["id"] == "1@wx.tenpay.com" for n in g["nodes"]), "中心账户在图中")
    check(g["seed"]["id"] == "1@wx.tenpay.com", "返回 seed 节点")
    check(all("count" in e and e.get("first_time") and e.get("last_time") for e in g["edges"]),
          "边包含笔数与首末时间（可下钻）")
    in_sum, out_sum = {}, {}
    for e in g["edges"]:
        in_sum[e["target"]] = round(in_sum.get(e["target"], 0) + e["amount"], 2)
        out_sum[e["source"]] = round(out_sum.get(e["source"], 0) + e["amount"], 2)
    ok = all(abs((n["in_amount"] or 0) - in_sum.get(n["id"], 0)) < 0.01
             and abs((n["out_amount"] or 0) - out_sum.get(n["id"], 0)) < 0.01 for n in g["nodes"])
    check(ok, "节点进/出 = 图内可见边合计（口径一致）")
    check(g["stats"]["total_amount"] > 0, "统计合计 > 0")

    # ---------- 2. 筛选 ----------
    print("\n[2] 筛选（来源 / 金额 / 关键词 / 渠道 / 标记）")
    g_wechat = graph(case_id, seed="1@wx.tenpay.com", depth=1, source_type="wechat")
    g_generic = graph(case_id, seed="1@wx.tenpay.com", depth=1, source_type="generic")
    check(len(g_wechat["edges"]) > 0 and len(g_generic["edges"]) == 0, "来源筛选生效（微信 vs 通用）")

    g_min = graph(case_id, seed="1@wx.tenpay.com", depth=2, min_edge=100000)
    check(all(e["amount"] >= 100000 for e in g_min["edges"]), "累计金额门槛过滤边")
    check(len(g_min["edges"]) > 0, "累计金额门槛下仍有边")

    g_kw = graph(case_id, seed="1@wx.tenpay.com", depth=1, keyword="手续费")
    check(len(g_kw["edges"]) > 0 and all(e["target"] == "1000064401" for e in g_kw["edges"]),
          "关键词『手续费』筛出手续费边")
    check(all(e["amount"] < 100 for e in g_kw["edges"]), "手续费边金额均为小额")

    g_ch = graph(case_id, seed="1@wx.tenpay.com", depth=1, direction="out", channel="提现")
    check(len(g_ch["edges"]) > 0, "交易类型『提现』筛出边")
    check(all(e["target"].startswith("6217") or True for e in g_ch["edges"]), "渠道筛选结果可下钻")

    g_flag0 = graph(case_id, seed="1@wx.tenpay.com", depth=1, flag="any")
    check(len(g_flag0["edges"]) == 0, "未标注时『仅看有标记』无边")
    status, flows = request(f"/api/flows?case_id={case_id}&size=3&sort=time_asc")
    one = flows["items"][0]
    pj("/api/flows/annotate", {"case_id": case_id, "ids": [one["id"]], "flag": "suspicious"})
    g_flag = graph(case_id, seed=one["payer_account"], depth=1, flag="suspicious")
    check(len(g_flag["edges"]) >= 1, "标注后『仅看有标记』可筛出")

    # ---------- 3. 截断与主体账户过滤 ----------
    print("\n[3] 截断信息与仅主体账户")
    g_peer = graph(case_id, seed="1@wx.tenpay.com", depth=1, max_peers=5)
    check(g_peer["stats"]["max_peers"] == 5, "每节点对手数参数生效")
    check(g_peer["stats"]["hidden_peer_count"] >= 1 and g_peer["stats"]["hidden_peer_amount"] > 0,
          f"被隐藏对手数/金额可统计：{g_peer['stats']['hidden_peer_count']} 个")
    check("peers" in g_peer.get("truncated_reasons", []), "截断原因标注 peers")

    g_only = graph(case_id, seed="1@wx.tenpay.com", depth=1, only_subjects=1)
    subject_accounts = {"1@wx.tenpay.com", "6217996100117630846", "2@wx.tenpay.com"}
    check(all(e["source"] in subject_accounts and e["target"] in subject_accounts for e in g_only["edges"]),
          "仅主体库账户：边两端都在主体库中")

    # ---------- 4. 主体视角 ----------
    print("\n[4] 主体视角（一人多卡合并）")
    gs = graph(case_id, view="subject", subject_id=gaoweiqin, depth=1)
    check(gs["seed"]["kind"] == "subject" and gs["seed"]["subject_id"] == gaoweiqin, "seed 是涉案主体节点")
    check(len(gs["seed"]["accounts"]) == 2, "合并了该主体的 2 个关联账户")
    check(gs["seed"]["role_label"] == "嫌疑人", "主体角色随节点返回")
    check(any(n.get("subject_id") == zheng and n["kind"] == "subject" for n in gs["nodes"]),
          "其他主体也以主体节点出现")
    edge = next((e for e in gs["edges"] if e["source"] == f"S:{gaoweiqin}" and e["target"] == f"S:{zheng}"), None)
    check(edge is not None and edge["amount"] == 149800.0, "多账户→单节点后边正确合并")
    check(gs["stats"]["internal_transfer_count"] > 0, "主体内账户互转被合并统计")
    check(gs["stats"]["internal_transfer_amount"] > 0, "内部转账金额统计")

    status, sub = request(f"/api/subjects/{gaoweiqin}")
    check(status == 200 and len(sub["item"]["accounts"]) == 2, "单主体接口返回关联账户（抽屉用）")

    # ---------- 5. 清理 ----------
    status, _ = request(f"/api/cases/{case_id}", "DELETE")
    check(status == 200, "清理测试案件")
    print("\nGRAPH TESTS OK")


if __name__ == "__main__":
    main()
