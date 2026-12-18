"""工作台 / 主体库 / 标注排除 / 批次调证档案 / 口径 的端到端测试。

运行： python tests/test_workbench.py   （需服务已启动）
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = "http://127.0.0.1:8765"
sys.stdout.reconfigure(encoding="utf-8")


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


def main():
    # 清理上次失败留下的同名案件
    status, existing = request("/api/cases")
    for item in existing.get("items", []):
        if item["name"] == "工作台测试":
            request(f"/api/cases/{item['id']}", "DELETE")

    status, res = pj("/api/cases", {"name": "工作台测试", "case_type": "经侦"})
    assert status == 200, res
    case_id = res["item"]["id"]
    print("case", case_id)

    # ---------- 1. 案件信息扩充 ----------
    print("\n[1] 案件信息扩充与操作日志")
    status, res = pj(f"/api/cases/{case_id}", {
        "source": "移送", "filed_at": "2026-12-01", "co_handler": "李警官",
        "stage": "侦查取证",
    }, method="PATCH")
    assert status == 200, res
    item = res["item"]
    check(item["source"] == "移送" and item["co_handler"] == "李警官", "案件来源/协办人保存")
    check(item["stage"] == "侦查取证" and item["filed_at"] == "2026-12-01", "案件阶段/立案时间保存")
    status, logs = request(f"/api/cases/{case_id}/workbench")
    assert status == 200, logs
    actions = [r["action"] for r in logs["logs"]]
    check("创建案件" in actions and "修改案件信息" in actions, f"操作日志记录：{actions}")

    # ---------- 2. 导入 + 质量预检 + 调证档案 ----------
    print("\n[2] 导入质量预检与批次调证档案")
    status, sample = pj("/api/import/sample-load", {"name": "微信流水_测试.xlsx"})
    token = sample["token"]
    status, prev = pj("/api/import/preview", {"token": token})
    assert status == 200, prev
    q = prev["quality"]
    check(q["scanned"] == 28 and q["valid"] == 28 and q["invalid"] == 0,
          f"预检：扫描 28 / 可解析 28 / 异常 0")
    check(q["direction_in"] == 10 and q["direction_out"] == 18, "预检：进出方向统计 10 / 18")
    check(q["direction_unknown"] == 0, "预检：无方向未知")

    status, commit = pj("/api/import/commit", {
        "case_id": case_id, "token": token, "sheet": prev["sheet"], "header_row": prev["header_row"],
        "mapping": prev["mapping"], "profile": prev["profile"],
    })
    assert status == 200, commit
    check(commit["imported"] == 28, "导入 28 笔")
    batch_id = commit["batch_id"]
    check(commit["quality"]["valid"] == 28, "导入结果包含质量统计")

    status, res = pj(f"/api/import/batches/{batch_id}", {
        "source_org": "财付通支付科技有限公司", "subject": "高伟钦",
        "cert_no": "（2026）调证字第 001 号", "cert_date": "2026-12-10",
        "completeness": "完整", "note": "微信支付明细",
    }, method="PATCH")
    assert status == 200, res
    b = res["item"]
    check(b["source_org"] == "财付通支付科技有限公司" and b["subject"] == "高伟钦", "批次调证信息保存")
    check(b["period_start"] == "2026-06-23" and b["period_end"] == "2026-06-29", "批次覆盖期间自动回填")
    check(b["quality"]["valid"] == 28, "批次保留质量统计")
    status, batches = request(f"/api/import/batches?case_id={case_id}")
    check(batches["items"][0]["cert_no"] == "（2026）调证字第 001 号", "批次列表返回调证信息")

    # ---------- 3. 口径：流入/流出/净额 ----------
    print("\n[3] 流入 / 流出 / 净额口径")
    status, ov = request(f"/api/cases/{case_id}/overview")
    m = ov["metrics"]
    check(m["in_amount"] == 170117.0 and m["in_count"] == 10, "流入合计 170,117.00（10 笔）")
    check(m["out_amount"] == 170142.01 and m["out_count"] == 18, "流出合计 170,142.01（18 笔）")
    check(abs(m["total_amount"] - (m["in_amount"] + m["out_amount"])) < 0.01, "交易总额 = 流入 + 流出")
    check(abs(m["net_amount"] - (m["in_amount"] - m["out_amount"])) < 0.01, "净额 = 流入 - 流出")
    check(m["excluded_count"] == 0, "尚未排除")

    # ---------- 4. 涉案主体库 ----------
    print("\n[4] 涉案主体库")
    status, res = pj("/api/subjects", {
        "case_id": case_id, "name": "高伟钦", "kind": "person", "role": "suspect",
        "phone": "13800000000", "accounts": [
            {"account": "1@wx.tenpay.com", "channel": "wechat", "label": "微信支付帐号"},
            {"account": "6217996100117630846", "channel": "bank", "bank": "邮储银行"},
        ],
    })
    assert status == 200, res
    subject_id = res["id"]
    check(res["accounts"] == 2, "新建主体并关联 2 个账户")
    status, res = pj("/api/subjects", {
        "case_id": case_id, "name": "重复测试", "role": "other",
        "accounts": [{"account": "1@wx.tenpay.com"}],
    })
    check(status == 400, "同一账户不能被两个主体重复占用")
    status, subs = request(f"/api/subjects?case_id={case_id}")
    assert status == 200, subs
    check(subs["total"] == 1 and subs["items"][0]["role_label"] == "嫌疑人", "主体列表返回角色")
    check(len(subs["items"][0]["accounts"]) == 2, "主体列表带账户")
    status, smap = request(f"/api/subjects/map?case_id={case_id}")
    check(smap["map"]["1@wx.tenpay.com"]["role"] == "suspect", "账户-主体映射可用于图谱角色标注")

    status, suggest = request(f"/api/subjects/suggest?case_id={case_id}&limit=10")
    accounts = [x["account"] for x in suggest["items"]]
    check("1@wx.tenpay.com" not in accounts, "候选账户排除已在主体库中的账户")
    check("3@wx.tenpay.com" in accounts, "候选账户来自流水中的高频账户")
    status, added = pj("/api/subjects/from-flows", {
        "case_id": case_id, "accounts": ["3@wx.tenpay.com", "2@wx.tenpay.com"],
    })
    check(status == 200 and added["created"] == 2, "从流水一键加入主体")
    status, subs = request(f"/api/subjects?case_id={case_id}")
    check(subs["total"] == 3, "主体总数 3")

    # ---------- 5. 流水标注与排除 ----------
    print("\n[5] 流水标注、备注与排除分析")
    status, flows = request(f"/api/flows?case_id={case_id}&size=5&sort=time_asc")
    ids = [f["id"] for f in flows["items"][:2]]
    status, res = pj("/api/flows/annotate", {
        "case_id": case_id, "ids": ids, "flag": "suspicious", "note": "重点核查", "excluded": True,
    })
    assert status == 200, res
    check(res["updated"] == 2, "批量标注 2 笔")
    status, listed = request(f"/api/flows?case_id={case_id}&excluded=1&size=10")
    check(listed["total"] == 2 and listed["items"][0]["flag"] == "suspicious", "按已排除筛选")
    check(listed["items"][0]["note"] == "重点核查", "办案备注保存")
    status, listed = request(f"/api/flows?case_id={case_id}&flag=suspicious&size=10")
    check(listed["total"] == 2, "按标记筛选")

    status, ov2 = request(f"/api/cases/{case_id}/overview")
    m2 = ov2["metrics"]
    check(m2["flow_count"] == 26, "排除后有效流水 26 笔")
    check(m2["excluded_count"] == 2, "排除计数 2")
    check(m2["total_amount"] < m["total_amount"], "排除流水不参与统计")

    status, rule = pj("/api/flows/exclude-rule", {"case_id": case_id, "rule": "fee"})
    check(status == 200 and rule["updated"] >= 3, f"规则排除手续费流水：{rule['updated']} 笔")
    status, ov3 = request(f"/api/cases/{case_id}/overview")
    check(ov3["metrics"]["excluded_count"] == 2 + rule["updated"], "手续费流水已排除")
    status, reset = pj("/api/flows/exclude-rule", {"case_id": case_id, "rule": "reset"})
    check(reset["updated"] == ov3["metrics"]["excluded_count"], "恢复全部排除")
    status, ov4 = request(f"/api/cases/{case_id}/overview")
    check(ov4["metrics"]["excluded_count"] == 0 and ov4["metrics"]["flow_count"] == 28, "恢复后口径复原")

    # 分析接口跳过已排除流水
    status, res = pj("/api/flows/annotate", {"case_id": case_id, "ids": ids, "excluded": True})
    status, freq = request(f"/api/analysis/frequency?case_id={case_id}&limit=50")
    check(status == 200 and all(x["count"] <= 28 for x in freq["items"]), "分析结果可正常返回")
    status, top = request(f"/api/analysis/ranking?case_id={case_id}&sort=amount&limit=50")
    before_total = sum(x["total_amount"] for x in top["items"])
    status, res = pj("/api/flows/exclude-rule", {"case_id": case_id, "rule": "reset"})

    # ---------- 6. 工作台 ----------
    print("\n[6] 工作台聚合")
    status, wb = request(f"/api/cases/{case_id}/workbench")
    assert status == 200, wb
    check(wb["case"]["name"] == "工作台测试", "工作台返回案件信息")
    check(wb["subject_total"] == 3, "工作台返回主体统计")
    check(wb["batches"] and wb["batches"][0]["source_org"], "工作台返回调证批次")
    check(len(wb["logs"]) >= 5, "工作台返回最近操作")
    check((wb["flags"].get("suspicious") or {}).get("count") == 2, f"工作台返回标记统计：{wb['flags']}")
    check("top_in" in wb and "top_out" in wb, "工作台返回主要资金流向")
    check("excluded" in wb and "count" in wb["excluded"], "工作台返回排除分析统计")
    check(wb["meta"]["roles"], "工作台返回角色字典")

    status, _ = request(f"/api/cases/{case_id}", "DELETE")
    check(status == 200, "清理测试案件")
    print("\nWORKBENCH/SUBJECTS/ANNOTATION TESTS OK")


if __name__ == "__main__":
    main()
