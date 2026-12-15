"""数据导入专项测试：真实微信流水 + 银行流水模板 + 多文件批量导入。

运行： python tests/test_import_wechat.py   （需服务已启动）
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
IMPORT_DIR = ROOT / "samples" / "import"
WECHAT = IMPORT_DIR / "微信流水_测试.xlsx"
BANK_TPL = IMPORT_DIR / "银行流水_模板.xlsx"

sys.stdout.reconfigure(encoding="utf-8")

from openpyxl import Workbook, load_workbook  # noqa: E402


def request(path, method="GET", body=None, headers=None):
    url = BASE + urllib.parse.quote(path, safe="/?=&%-_.~:")
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8") or "{}")


def post_json(path, payload):
    return request(path, "POST", json.dumps(payload).encode("utf-8"), {"Content-Type": "application/json"})


def upload(path: Path, name: str | None = None):
    return request(
        f"/api/import/upload?filename={urllib.parse.quote(name or path.name)}", "POST",
        path.read_bytes(), {"Content-Type": "application/octet-stream"},
    )


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)
    print("  ✓", msg)


def build_bank_file(path: Path) -> None:
    """按银行模板的 37 列表头生成 3 行数据（借 / 贷 / 借）。"""
    wb = load_workbook(BANK_TPL, read_only=True)
    headers = [str(c) for c in next(wb.active.iter_rows(values_only=True))]
    wb.close()

    rows = [
        {"查询账号": "6222000011112222", "查询账号姓名": "张三", "对方账号姓名": "李四",
         "对方账号卡号": "6217000099998888", "金额": 1000.00, "余额": 9000.00, "借贷标志": "借",
         "交易类型": "转账", "交易结果": "成功", "交易时间": "2026-07-01 10:00:00",
         "账号开户行": "工商银行", "交易流水号": "BANK-1", "交易摘要": "转账支出",
         "对方账号开户行": "建设银行", "币种": "人民币", "交易网点名称": "城东支行"},
        {"查询账号": "6222000011112222", "查询账号姓名": "张三", "对方账号姓名": "王五",
         "对方账号卡号": "6217000077776666", "金额": 500.00, "余额": 9500.00, "借贷标志": "贷",
         "交易类型": "转账", "交易结果": "成功", "交易时间": "2026-07-02 11:00:00",
         "账号开户行": "工商银行", "交易流水号": "BANK-2", "交易摘要": "转账收入",
         "对方账号开户行": "农业银行", "币种": "人民币", "现金标志": "转"},
        {"查询账号": "6222000011112222", "查询账号姓名": "张三", "对方账号姓名": "李四",
         "对方账号卡号": "6217000099998888", "金额": 2000.00, "余额": 7500.00, "借贷标志": "借",
         "交易类型": "转账", "交易结果": "成功", "交易时间": "2026-07-03 09:30:00",
         "账号开户行": "工商银行", "交易流水号": "BANK-3", "交易摘要": "转账支出",
         "对方账号开户行": "建设银行", "币种": "人民币"},
    ]
    out = Workbook()
    ws = out.active
    ws.title = "sheet_1"
    ws.append(headers)
    for item in rows:
        ws.append([item.get(h, "") for h in headers])
    out.save(path)


def main() -> None:
    assert WECHAT.is_file(), f"缺少样例文件：{WECHAT}"
    assert BANK_TPL.is_file(), f"缺少样例文件：{BANK_TPL}"

    # 清理上次失败留下的同名测试案件
    status, existing = request("/api/cases")
    if status == 200:
        for item in existing.get("items", []):
            if item["name"] == "微信导入专项测试":
                request(f"/api/cases/{item['id']}", "DELETE")

    status, res = post_json("/api/cases", {"name": "微信导入专项测试", "case_type": "反诈"})
    assert status == 200, res
    case_id = res["item"]["id"]
    print(f"测试案件 case_id={case_id}")

    tmp_dir = ROOT / "tests" / ".tmp_sample"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    bank_data_path = tmp_dir / "银行流水_样例.xlsx"
    build_bank_file(bank_data_path)

    # ---------- 1. 微信文件预览 ----------
    print("\n[1] 微信流水预览")
    status, up_wx = upload(WECHAT)
    assert status == 200, up_wx
    status, prev_wx = post_json("/api/import/preview", {"token": up_wx["token"]})
    assert status == 200, prev_wx
    check(prev_wx["profile"] == "wechat", f"识别为微信流水：{prev_wx['profile']}")
    check(prev_wx["has_data"] and prev_wx["data_rows"] == 28, f"数据行数 28：{prev_wx['data_rows']}")
    m = prev_wx["mapping"]
    for key in ("tx_time", "amount", "direction", "self_account", "payer_account", "payee_account",
                "merchant_name", "order_no", "serial_no", "payee_card", "payee_bank", "payment_type"):
        check(key in m, f"自动映射 {key} → {prev_wx['headers'][m[key]] if key in m else '缺失'}")
    check("payee_name" not in m and "payer_name" not in m, "银行机构列未被误映射为户名")
    check(all(s["ok"] for s in prev_wx["sample"]), "预览样本行全部可解析")
    check(len(prev_wx["extra_columns"]) >= 10, f"未映射列保留：{len(prev_wx['extra_columns'])} 列")

    # ---------- 2. 银行模板（只有表头） ----------
    print("\n[2] 银行流水模板（仅表头）")
    status, up_tpl = upload(BANK_TPL)
    assert status == 200, up_tpl
    status, prev_tpl = post_json("/api/import/preview", {"token": up_tpl["token"]})
    assert status == 200, prev_tpl
    check(prev_tpl["profile"] == "bank", f"识别为银行流水：{prev_tpl['profile']}")
    check(prev_tpl["has_data"] is False and prev_tpl["data_rows"] == 0, "模板无数据行，不报错")
    check(any("未发现可导入的数据行" in w for w in prev_tpl["warnings"]), "给出友好提示")

    # ---------- 3. 银行数据文件预览 ----------
    print("\n[3] 银行流水（含数据）")
    status, up_bank = upload(bank_data_path)
    assert status == 200, up_bank
    status, prev_bank = post_json("/api/import/preview", {"token": up_bank["token"]})
    assert status == 200, prev_bank
    check(prev_bank["profile"] == "bank", "识别为银行流水")
    check(prev_bank["has_data"] and prev_bank["data_rows"] == 3, "数据行数 3")
    bm = prev_bank["mapping"]
    check("self_account" in bm and bm["self_account"] == prev_bank["headers"].index("查询账号"), "查询账号 → 本方账号")
    check("cp_account" in bm and bm["cp_account"] == prev_bank["headers"].index("对方账号卡号"), "对方卡号 → 对方账号")
    check("dc_flag" in bm, "借贷标志已映射")

    # ---------- 4. 多文件同时导入 ----------
    print("\n[4] 多文件批量导入")
    files = []
    for token, prev in ((up_wx["token"], prev_wx), (up_bank["token"], prev_bank)):
        files.append({
            "token": token, "sheet": prev["sheet"], "header_row": prev["header_row"],
            "mapping": prev["mapping"], "profile": prev["profile"],
        })
    status, commit = post_json("/api/import/commit", {"case_id": case_id, "dedupe": True, "files": files})
    assert status == 200, commit
    check(len(commit["results"]) == 2, "返回 2 个文件结果")
    for r in commit["results"]:
        check(r["status"] == "done" and r["failed"] == 0, f"{r['filename']} 导入成功 {r['imported']} 笔")
    check(commit["summary"]["imported"] == 31, f"合计导入 31 笔：{commit['summary']['imported']}")

    # 空模板导入 → empty，不视为失败
    status, commit_tpl = post_json("/api/import/commit", {
        "case_id": case_id, "token": up_tpl["token"], "sheet": prev_tpl["sheet"],
        "header_row": prev_tpl["header_row"], "mapping": prev_tpl["mapping"], "profile": prev_tpl["profile"],
    })
    assert status == 200, commit_tpl
    check(commit_tpl["status"] == "empty" and commit_tpl["imported"] == 0, "空模板导入状态 empty")

    # ---------- 5. 校验入库数据 ----------
    print("\n[5] 入库结果校验")
    status, flows = request(f"/api/flows?case_id={case_id}&size=100&sort=time_asc")
    assert status == 200, flows
    items = flows["items"]
    check(flows["total"] == 31, f"流水总数 31：{flows['total']}")

    by_amt = {}
    for row in items:
        by_amt.setdefault(round(row["amount"], 2), []).append(row)

    f211 = by_amt[211.8][0]
    check(f211["payer_account"] == "1@wx.tenpay.com" and f211["payee_account"] == "6217996100117630846",
          "提现：本方微信帐号 → 银行卡号")
    check(f211["payee_bank"] == "邮储银行" and f211["payee_name"] == "高伟钦", "提现：收款银行 / 户名正确")
    check(f211["self_account"] == "1@wx.tenpay.com" and f211["self_name"] == "高伟钦", "本方账号 / 户名回填")
    check(f211["payee_card"] == "6217996100117630846", "提现：收款银行卡号单独保存")
    check(f211["direction"] == "出" and f211["source_type"] == "wechat", "出账方向与来源标记")

    f117 = by_amt[117.0][0]
    check(f117["payer_card"] == "6236330054206613863" and f117["payer_bank"] == "微众银行",
          "入账：对方银行卡号 / 银行保留（即使帐号取微信支付帐号）")

    f021 = by_amt[0.21][0]
    check(f021["payee_account"] == "1000064401" and f021["payee_name"] == "财付通支付科技有限公司",
          "手续费：商户号作为收款账号")
    check(f021["payee_name"] == f021["merchant_name"], "商户名称作为收款户名")

    f25 = by_amt[25.0][0]
    check(f25["payee_account"] == "3@wx.tenpay.com" and f25["payee_name"] == "林金美", "转账：对方微信帐号与户名")
    check(f25["payer_name"] == "高伟钦", "本方户名由同案入账记录补齐")
    check(f25["serial_no"] and f25["order_no"], "流水号 / 订单号入库")

    incoming = [r for r in items if r["direction"] == "进"]
    check(len(incoming) >= 10, f"入账记录 {len(incoming)} 笔")
    named = [r for r in incoming if r["payer_name"] and r["payee_account"] == "1@wx.tenpay.com"]
    check(len(named) >= 5, "入账：对方户名从「姓名(ID)」格式中提取")

    extra_rows = [r for r in items if r.get("extra_json") and r["source_type"] == "wechat"]
    check(len(extra_rows) == 28, "微信 28 行均保留扩展字段")
    extra = json.loads(extra_rows[0]["extra_json"])
    check("序号" in extra and "交易支付设备ip" in extra and "支付类型#2" in extra,
          "扩展字段含未映射列（含重名列 #2）")

    bank_rows = [r for r in items if r["source_type"] == "bank"]
    check(len(bank_rows) == 3, "银行流水 3 笔")
    b1 = next(r for r in bank_rows if r["serial_no"] == "BANK-1")
    check(b1["payer_account"] == "6222000011112222" and b1["payee_account"] == "6217000099998888",
          "银行「借」：本方 → 对方")
    check(b1["payer_name"] == "张三" and b1["payee_name"] == "李四", "银行收付户名正确")
    b2 = next(r for r in bank_rows if r["serial_no"] == "BANK-2")
    check(b2["payer_account"] == "6217000077776666" and b2["payee_account"] == "6222000011112222",
          "银行「贷」：对方 → 本方")
    check(b2["direction"] == "进", "银行贷方方向为进")
    check(b2["cash_flag"] == "转" and b2["self_bank"] == "工商银行", "银行现金标志 / 本方开户行入库")
    check("交易网点名称" in json.loads(b1["extra_json"]), "银行未映射列保留在扩展字段")

    # ---------- 6. 重复导入去重 ----------
    print("\n[6] 重复导入去重")
    status, up_again = upload(WECHAT)
    assert status == 200
    status, prev_again = post_json("/api/import/preview", {"token": up_again["token"]})
    assert status == 200
    check(prev_again["template_applied"] is True, "同格式文件自动套用历史映射模板")
    status, commit_again = post_json("/api/import/commit", {
        "case_id": case_id, "token": up_again["token"], "sheet": prev_again["sheet"],
        "header_row": prev_again["header_row"], "mapping": prev_again["mapping"],
        "profile": prev_again["profile"], "dedupe": True,
    })
    assert status == 200, commit_again
    check(commit_again["imported"] == 0 and commit_again["duplicates"] == 28,
          f"重复导入全部去重：{commit_again['imported']} / {commit_again['duplicates']}")

    status, flows2 = request(f"/api/flows?case_id={case_id}&size=1")
    check(flows2["total"] == 31, "重复导入后总数仍为 31")

    # ---------- 7. 清理 ----------
    status, _ = request(f"/api/cases/{case_id}", "DELETE")
    check(status == 200, "清理测试案件")
    print("\nWECHAT/BANK IMPORT TESTS OK")


if __name__ == "__main__":
    main()
