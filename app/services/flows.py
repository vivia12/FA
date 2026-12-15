"""资金流水查询、实体检索与导出。"""
from __future__ import annotations

import csv
import io
import time

import db
from server import ApiError, route
from services import cases
from util import human_money, parse_day

SORTABLE = {
    "time_desc": "tx_time DESC, id DESC",
    "time_asc": "tx_time ASC, id ASC",
    "amount_desc": "amount DESC, tx_time DESC",
    "amount_asc": "amount ASC, tx_time DESC",
}

EXPORT_COLUMNS = [
    ("id", "主键ID", 8),
    ("tx_time", "交易时间", 20),
    ("serial_no", "交易流水号", 22),
    ("order_no", "支付订单号", 22),
    ("amount", "金额(元)", 14),
    ("direction", "进出", 8),
    ("payer_name", "付款人", 14),
    ("payer_bank", "付款银行", 18),
    ("payer_account", "付款账号", 22),
    ("payer_card", "付款银行卡号", 22),
    ("payee_name", "收款人", 14),
    ("payee_bank", "收款银行", 18),
    ("payee_account", "收款账号", 22),
    ("payee_card", "收款银行卡号", 22),
    ("summary", "业务标注", 20),
    ("dc_flag", "借贷标志", 10),
    ("channel", "交易类型", 18),
    ("payment_type", "支付类型", 14),
    ("trade_result", "交易结果", 10),
    ("merchant_name", "商户名称", 18),
    ("merchant_no", "商户号", 14),
    ("balance", "余额", 14),
    ("self_account", "本方账号", 22),
    ("self_name", "本方户名", 14),
    ("source_type", "数据来源", 10),
    ("batch_id", "导入批次", 10),
    ("flag", "办案标记", 10),
    ("excluded", "排除分析", 10),
    ("note", "办案备注", 24),
    ("remark", "备注", 20),
    ("extra_json", "扩展字段(JSON)", 40),
]

_FLAG_MAP = {"suspicious": "可疑", "key": "重点", "verified": "已核实"}


def _export_value(row, key):
    value = row[key]
    if value is None:
        return ""
    if key == "flag":
        return _FLAG_MAP.get(value, value)
    if key == "excluded":
        return "是" if value else "否"
    return value


def build_where(ctx) -> tuple[str, list]:
    case_id = ctx.arg_int("case_id")
    if not case_id:
        raise ApiError("缺少 case_id")
    clauses = ["case_id = ?"]
    params: list = [case_id]

    def like(field: str, value: str):
        if value:
            clauses.append(f"{field} LIKE ?")
            params.append(f"%{value}%")

    like("payer_name", (ctx.arg("payer") or "").strip())
    like("payee_name", (ctx.arg("payee") or "").strip())
    like("payer_account", (ctx.arg("payer_account") or "").strip())
    like("payee_account", (ctx.arg("payee_account") or "").strip())

    for arg_name, column in (("payer_accounts", "payer_account"), ("payee_accounts", "payee_account")):
        values = [v.strip() for v in (ctx.arg(arg_name) or "").split(",") if v.strip()]
        if values:
            clauses.append(f"{column} IN ({','.join('?' * len(values))})")
            params += values
    like("summary", (ctx.arg("summary") or "").strip())
    like("remark", (ctx.arg("keyword") or "").strip())

    text = (ctx.arg("text") or "").strip()
    if text:
        clauses.append(
            "(COALESCE(summary,'') LIKE ? OR COALESCE(remark,'') LIKE ? OR "
            "COALESCE(channel,'') LIKE ? OR COALESCE(merchant_name,'') LIKE ?)"
        )
        params += [f"%{text}%"] * 4

    q = (ctx.arg("q") or "").strip()
    if q:
        clauses.append(
            "(payer_name LIKE ? OR payee_name LIKE ? OR payer_account LIKE ? OR "
            "payee_account LIKE ? OR summary LIKE ? OR remark LIKE ? OR serial_no LIKE ? OR "
            "order_no LIKE ? OR merchant_name LIKE ? OR merchant_no LIKE ? OR self_account LIKE ?)"
        )
        params += [f"%{q}%"] * 11

    account = (ctx.arg("account") or "").strip()
    if account:
        clauses.append("(payer_account LIKE ? OR payee_account LIKE ? OR payer_name LIKE ? OR payee_name LIKE ?)")
        params += [f"%{account}%"] * 4

    min_amount = ctx.arg_float("min_amount")
    if min_amount is not None:
        clauses.append("amount >= ?")
        params.append(min_amount)
    max_amount = ctx.arg_float("max_amount")
    if max_amount is not None:
        clauses.append("amount <= ?")
        params.append(max_amount)

    start = parse_day(ctx.arg("start"))
    if start:
        clauses.append("tx_time >= ?")
        params.append(start)
    end = parse_day(ctx.arg("end"))
    if end:
        if len(str(ctx.arg("end"))) <= 10:
            end = end[:10] + " 23:59:59"
        clauses.append("tx_time <= ?")
        params.append(end)

    dc = (ctx.arg("direction") or "").strip()
    if dc:
        clauses.append("direction = ?")
        params.append(dc)

    source_type = (ctx.arg("source_type") or "").strip()
    if source_type:
        clauses.append("source_type = ?")
        params.append(source_type)

    batch_id = ctx.arg_int("batch_id")
    if batch_id:
        clauses.append("batch_id = ?")
        params.append(batch_id)

    like("channel", (ctx.arg("channel") or "").strip())
    like("payment_type", (ctx.arg("payment_type") or "").strip())

    excluded = (ctx.arg("excluded") or "").strip()
    if excluded == "1":
        clauses.append("COALESCE(excluded,0)=1")
    elif excluded == "0":
        clauses.append("COALESCE(excluded,0)=0")

    flag = (ctx.arg("flag") or "").strip()
    if flag == "any":
        clauses.append("COALESCE(flag,'')<>''")
    elif flag:
        clauses.append("flag = ?")
        params.append(flag)

    return " AND ".join(clauses), params


@route("GET", r"/api/flows")
def list_flows(ctx):
    where, params = build_where(ctx)
    page = max(1, ctx.arg_int("page", 1))
    size = min(500, max(1, ctx.arg_int("size", 50)))
    sort = SORTABLE.get(ctx.arg("sort") or "time_desc", SORTABLE["time_desc"])

    total_row = db.query_one(
        f"SELECT COUNT(*) c, COALESCE(SUM(amount),0) s FROM flows WHERE {where}", tuple(params)
    )
    rows = db.query(
        f"SELECT * FROM flows WHERE {where} ORDER BY {sort} LIMIT ? OFFSET ?",
        tuple(params) + (size, (page - 1) * size),
    )
    items = []
    for r in rows:
        item = dict(r)
        item["amount_label"] = human_money(item["amount"])
        items.append(item)
    return {
        "items": items,
        "total": total_row["c"],
        "sum_amount": round(total_row["s"], 2),
        "sum_amount_label": human_money(total_row["s"]),
        "page": page,
        "size": size,
        "pages": (total_row["c"] + size - 1) // size,
    }


@route("GET", r"/api/flows/(?P<flow_id>\d+)")
def flow_detail(ctx):
    row = db.query_one("SELECT * FROM flows WHERE id=?", (int(ctx.params["flow_id"]),))
    if not row:
        raise ApiError("流水不存在", 404)
    return {"item": dict(row)}


@route("GET", r"/api/entities")
def entities(ctx):
    """人员/账号检索：用于选择分析对象。"""
    case_id = ctx.arg_int("case_id")
    q = (ctx.arg("q") or "").strip()
    limit = min(200, max(1, ctx.arg_int("limit", 30)))
    kind = ctx.arg("kind") or "account"
    like = f"%{q}%"

    if kind == "person":
        rows = db.query(
            """SELECT name, COUNT(*) AS cnt, SUM(amount) AS amt FROM (
                 SELECT payer_name AS name, amount FROM flows WHERE case_id=? AND COALESCE(excluded,0)=0 AND payer_name<>''
                 UNION ALL
                 SELECT payee_name, amount FROM flows WHERE case_id=? AND COALESCE(excluded,0)=0 AND payee_name<>''
               ) WHERE name LIKE ? GROUP BY name ORDER BY amt DESC LIMIT ?""",
            (case_id, case_id, like, limit),
        )
        return {"items": [{"name": r["name"], "count": r["cnt"], "amount": round(r["amt"] or 0, 2)} for r in rows]}

    rows = db.query(
        """SELECT account, MAX(name) AS name, COUNT(*) AS cnt, SUM(amount) AS amt,
                  SUM(CASE WHEN side='out' THEN amount ELSE 0 END) AS out_amt,
                  SUM(CASE WHEN side='in' THEN amount ELSE 0 END) AS in_amt
           FROM (
             SELECT payer_account AS account, payer_name AS name, 'out' AS side, amount
               FROM flows WHERE case_id=? AND COALESCE(excluded,0)=0 AND payer_account<>''
             UNION ALL
             SELECT payee_account, payee_name, 'in', amount
               FROM flows WHERE case_id=? AND COALESCE(excluded,0)=0 AND payee_account<>''
           )
           WHERE account LIKE ? OR name LIKE ?
           GROUP BY account ORDER BY amt DESC LIMIT ?""",
        (case_id, case_id, like, like, limit),
    )
    return {
        "items": [
            {
                "account": r["account"],
                "name": r["name"],
                "count": r["cnt"],
                "amount": round(r["amt"] or 0, 2),
                "in_amount": round(r["in_amt"] or 0, 2),
                "out_amount": round(r["out_amt"] or 0, 2),
            }
            for r in rows
        ]
    }


@route("POST", r"/api/flows/annotate")
def annotate_flows(ctx):
    """批量设置办案标记 / 备注 / 排除分析。"""
    body = ctx.json_body()
    case_id = int(body.get("case_id") or 0)
    if not db.query_one("SELECT 1 FROM cases WHERE id=?", (case_id,)):
        raise ApiError("案件不存在", 404)
    raw_ids = body.get("ids") or []
    if not isinstance(raw_ids, list):
        raise ApiError("ids 必须是数组")
    ids: list[int] = []
    for value in raw_ids[:5000]:
        try:
            ids.append(int(value))
        except (TypeError, ValueError):
            continue
    if not ids:
        raise ApiError("请先勾选流水")

    sets, params = [], []
    labels = []
    if "flag" in body:
        flag = str(body["flag"] or "").strip()
        if flag and flag not in _FLAG_MAP:
            raise ApiError("不支持的标记")
        sets.append("flag = ?")
        params.append(flag)
        labels.append("标记=" + (_FLAG_MAP.get(flag, flag) or "清除"))
    if "excluded" in body:
        sets.append("excluded = ?")
        params.append(1 if body["excluded"] else 0)
        labels.append("排除分析" if body["excluded"] else "恢复分析")
    if "note" in body:
        sets.append("note = ?")
        params.append(str(body["note"] or "")[:300])
        labels.append("备注")
    if not sets:
        raise ApiError("没有需要更新的字段")

    conn = db.connect()
    marks = ",".join("?" * len(ids))
    cur = conn.execute(
        f"UPDATE flows SET {', '.join(sets)} WHERE case_id=? AND id IN ({marks})",
        tuple(params + [case_id] + ids),
    )
    conn.commit()
    updated = cur.rowcount
    if updated:
        cases.log(case_id, "标注流水", f"{updated} 笔：" + "、".join(labels))
    return {"updated": updated}


@route("POST", r"/api/flows/exclude-rule")
def exclude_rule(ctx):
    """按规则批量排除分析：手续费、小额流水，或全部恢复。"""
    body = ctx.json_body()
    case_id = int(body.get("case_id") or 0)
    if not db.query_one("SELECT 1 FROM cases WHERE id=?", (case_id,)):
        raise ApiError("案件不存在", 404)
    rule = str(body.get("rule") or "").strip()
    conn = db.connect()
    if rule == "fee":
        cur = conn.execute(
            """UPDATE flows SET excluded=1 WHERE case_id=? AND COALESCE(excluded,0)=0 AND (
                 COALESCE(summary,'') LIKE '%手续费%' OR COALESCE(remark,'') LIKE '%手续费%'
                 OR COALESCE(channel,'') LIKE '%手续费%')""",
            (case_id,),
        )
        label = "手续费流水"
    elif rule == "small":
        try:
            value = float(body.get("value") or 0)
        except (TypeError, ValueError):
            value = 0
        if value <= 0:
            raise ApiError("请输入正确的金额阈值")
        cur = conn.execute(
            "UPDATE flows SET excluded=1 WHERE case_id=? AND COALESCE(excluded,0)=0 AND amount < ?",
            (case_id, value),
        )
        label = f"小额流水（<{value:g} 元）"
    elif rule == "reset":
        cur = conn.execute(
            "UPDATE flows SET excluded=0 WHERE case_id=? AND COALESCE(excluded,0)=1", (case_id,)
        )
        label = "恢复全部排除流水"
    else:
        raise ApiError("不支持的规则")
    conn.commit()
    updated = cur.rowcount
    if updated:
        cases.log(case_id, "规则排除流水", f"{label}：{updated} 笔")
    return {"updated": updated}


def _export_rows(case_id: int, where: str, params: list):
    return db.query(f"SELECT * FROM flows WHERE {where} ORDER BY tx_time", tuple(params))


@route("GET", r"/api/flows/export")
def export_flows(ctx):
    where, params = build_where(ctx)
    fmt = (ctx.arg("format") or "xlsx").lower()
    rows = _export_rows(int(ctx.arg("case_id")), where, params)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    (db.DATA_DIR / "exports").mkdir(parents=True, exist_ok=True)

    if fmt == "csv":
        buf = io.StringIO()
        buf.write("\ufeff")
        writer = csv.writer(buf)
        writer.writerow([label for _, label, _ in EXPORT_COLUMNS])
        for r in rows:
            writer.writerow([_export_value(r, key) for key, _, _ in EXPORT_COLUMNS])
        name = f"流水明细_{stamp}.csv"
        target = db.DATA_DIR / "exports" / name
        target.write_text(buf.getvalue(), encoding="utf-8")
        return {"url": f"/download/{name}", "name": name, "count": len(rows)}

    from openpyxl import Workbook

    wb = Workbook(write_only=True)
    ws = wb.create_sheet("资金流水")
    ws.append([label for _, label, _ in EXPORT_COLUMNS])
    for r in rows:
        ws.append([_export_value(r, key) for key, _, _ in EXPORT_COLUMNS])
    name = f"流水明细_{stamp}.xlsx"
    target = db.DATA_DIR / "exports" / name
    wb.save(target)
    return {"url": f"/download/{name}", "name": name, "count": len(rows)}
