"""案件：创建、查询、概览统计、操作日志与工作台。"""
from __future__ import annotations

import json
import random
from datetime import datetime

import db
from server import ApiError, route
from services import constants
from util import human_money

CASE_TYPES = ["刑侦", "经侦", "反诈", "纪检", "禁毒", "其他"]
STATUS_LABEL = {"analyzing": "分析中", "done": "分析完成", "archived": "已归档"}

# 方向口径：优先用 direction；若缺失但有本方账号，则按「本方」推断进出
_IN = "(COALESCE(direction,'')='进' OR (COALESCE(direction,'')='' AND COALESCE(self_account,'')<>'' AND payee_account=self_account))"
_OUT = "(COALESCE(direction,'')='出' OR (COALESCE(direction,'')='' AND COALESCE(self_account,'')<>'' AND payer_account=self_account))"
_UNKNOWN = f"(NOT {_IN} AND NOT {_OUT})"
ACTIVE = "COALESCE(excluded,0)=0"


def _gen_case_no() -> str:
    while True:
        no = "FA" + datetime.now().strftime("%Y%m%d%H%M%S") + str(random.randint(10, 99))
        if not db.query_one("SELECT 1 FROM cases WHERE case_no = ?", (no,)):
            return no


def log(case_id: int, action: str, detail: str = "", actor: str = "") -> None:
    """案件操作日志。"""
    if not case_id:
        return
    db.execute(
        "INSERT INTO case_logs(case_id, action, detail, actor, created_at) VALUES(?,?,?,?,?)",
        (case_id, action, (detail or "")[:500], actor or "", db.now()),
    )


def _row_to_case(row) -> dict:
    item = dict(row)
    item["status_label"] = STATUS_LABEL.get(item["status"], item["status"])
    stats = db.query_one(
        f"""SELECT COUNT(*) AS c, COALESCE(SUM(amount),0) AS s,
                   COALESCE(SUM(CASE WHEN {_IN} THEN amount ELSE 0 END),0) AS in_s,
                   COALESCE(SUM(CASE WHEN {_OUT} THEN amount ELSE 0 END),0) AS out_s,
                   COALESCE(SUM(CASE WHEN {_UNKNOWN} THEN 1 ELSE 0 END),0) AS unknown_c,
                   COALESCE(SUM(CASE WHEN {_UNKNOWN} THEN amount ELSE 0 END),0) AS unknown_s
            FROM flows WHERE case_id = ? AND {ACTIVE}""",
        (item["id"],),
    )
    item["flow_count"] = stats["c"] if stats else 0
    item["total_amount"] = round(stats["s"], 2) if stats else 0
    item["in_amount"] = round(stats["in_s"], 2) if stats else 0
    item["out_amount"] = round(stats["out_s"], 2) if stats else 0
    item["net_amount"] = round(item["in_amount"] - item["out_amount"], 2)
    item["direction_unknown_count"] = stats["unknown_c"] if stats else 0
    item["direction_unknown_amount"] = round(stats["unknown_s"], 2) if stats else 0
    excluded = db.query_one(
        "SELECT COUNT(*) AS c FROM flows WHERE case_id = ? AND COALESCE(excluded,0)=1", (item["id"],)
    )
    item["excluded_count"] = excluded["c"] if excluded else 0
    acc = db.query_one(
        f"""
        SELECT COUNT(DISTINCT a) AS n FROM (
            SELECT payer_account AS a FROM flows WHERE case_id = ? AND {ACTIVE} AND payer_account <> ''
            UNION
            SELECT payee_account FROM flows WHERE case_id = ? AND {ACTIVE} AND payee_account <> ''
        )""",
        (item["id"], item["id"]),
    )
    item["account_count"] = acc["n"] if acc else 0
    per = db.query_one(
        f"""
        SELECT COUNT(DISTINCT a) AS n FROM (
            SELECT payer_name AS a FROM flows WHERE case_id = ? AND {ACTIVE} AND payer_name <> ''
            UNION
            SELECT payee_name FROM flows WHERE case_id = ? AND {ACTIVE} AND payee_name <> ''
        )""",
        (item["id"], item["id"]),
    )
    item["person_count"] = per["n"] if per else 0
    subject = db.query_one("SELECT COUNT(*) AS c FROM subjects WHERE case_id = ?", (item["id"],))
    item["subject_count"] = subject["c"] if subject else 0
    return item


@route("GET", r"/api/cases")
def list_cases(ctx):
    keyword = (ctx.arg("q") or "").strip()
    status = (ctx.arg("status") or "").strip()
    sql = "SELECT * FROM cases WHERE 1=1"
    params: list = []
    if keyword:
        sql += " AND (name LIKE ? OR case_no LIKE ? OR handler LIKE ? OR co_handler LIKE ?)"
        like = f"%{keyword}%"
        params += [like, like, like, like]
    if status:
        sql += " AND status = ?"
        params.append(status)
    sql += " ORDER BY id DESC LIMIT 200"
    return {"items": [_row_to_case(r) for r in db.query(sql, tuple(params))]}


@route("POST", r"/api/cases")
def create_case(ctx):
    body = ctx.json_body()
    name = str(body.get("name") or "").strip()
    if not name:
        raise ApiError("案件名称不能为空")
    if len(name) > 40:
        raise ApiError("案件名称最多 40 个字")
    case_no = str(body.get("case_no") or "").strip() or _gen_case_no()
    if db.query_one("SELECT 1 FROM cases WHERE case_no = ?", (case_no,)):
        raise ApiError("案件编号已存在")
    ts = db.now()
    case_id = db.execute(
        """INSERT INTO cases(case_no, name, case_type, region, handler, status, remark,
             source, filed_at, co_handler, stage, created_at, updated_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            case_no,
            name,
            str(body.get("case_type") or "刑侦"),
            str(body.get("region") or ""),
            str(body.get("handler") or ""),
            "analyzing",
            str(body.get("remark") or ""),
            str(body.get("source") or ""),
            str(body.get("filed_at") or ""),
            str(body.get("co_handler") or ""),
            str(body.get("stage") or ""),
            ts,
            ts,
        ),
    )
    log(case_id, "创建案件", f"案件名称：{name}")
    row = db.query_one("SELECT * FROM cases WHERE id = ?", (case_id,))
    return {"item": _row_to_case(row)}


@route("GET", r"/api/cases/(?P<case_id>\d+)")
def get_case(ctx):
    row = db.query_one("SELECT * FROM cases WHERE id = ?", (int(ctx.params["case_id"]),))
    if not row:
        raise ApiError("案件不存在", 404)
    return {"item": _row_to_case(row)}


@route("PATCH", r"/api/cases/(?P<case_id>\d+)")
def update_case(ctx):
    case_id = int(ctx.params["case_id"])
    if not db.query_one("SELECT 1 FROM cases WHERE id = ?", (case_id,)):
        raise ApiError("案件不存在", 404)
    body = ctx.json_body()
    # 案件编号允许补录/更正（立案后才确定正式案号），需保证唯一
    if "case_no" in body:
        new_no = str(body.get("case_no") or "").strip()
        if not new_no:
            raise ApiError("案件编号不能为空")
        if db.query_one("SELECT 1 FROM cases WHERE case_no = ? AND id <> ?", (new_no, case_id)):
            raise ApiError("案件编号已存在")
    fields, params = [], []
    for key in ("name", "case_no", "case_type", "region", "handler", "status", "remark",
                "source", "filed_at", "co_handler", "stage"):
        if key in body:
            fields.append(f"{key} = ?")
            params.append(str(body[key] or ""))
    if not fields:
        raise ApiError("没有需要更新的字段")
    fields.append("updated_at = ?")
    params.append(db.now())
    params.append(case_id)
    db.execute(f"UPDATE cases SET {', '.join(fields)} WHERE id = ?", tuple(params))
    log(case_id, "修改案件信息", "、".join(sorted(k for k in body if k in (
        "name", "case_no", "case_type", "region", "handler", "status", "remark", "source",
        "filed_at", "co_handler", "stage"))))
    row = db.query_one("SELECT * FROM cases WHERE id = ?", (case_id,))
    return {"item": _row_to_case(row)}


@route("DELETE", r"/api/cases/(?P<case_id>\d+)")
def delete_case(ctx):
    case_id = int(ctx.params["case_id"])
    if not db.query_one("SELECT 1 FROM cases WHERE id = ?", (case_id,)):
        raise ApiError("案件不存在", 404)
    db.execute("DELETE FROM cases WHERE id = ?", (case_id,))
    return {"ok": True}


def _daily_series(case_id: int, limit_days: int | None = 120) -> list[dict]:
    rows = db.query(
        f"""SELECT substr(tx_time,1,10) AS d, COUNT(*) AS c, SUM(amount) AS s,
                   COALESCE(SUM(CASE WHEN {_IN} THEN amount ELSE 0 END),0) AS in_s,
                   COALESCE(SUM(CASE WHEN {_OUT} THEN amount ELSE 0 END),0) AS out_s,
                   COALESCE(SUM(CASE WHEN {_IN} THEN 1 ELSE 0 END),0) AS in_c,
                   COALESCE(SUM(CASE WHEN {_OUT} THEN 1 ELSE 0 END),0) AS out_c
            FROM flows WHERE case_id = ? AND {ACTIVE} GROUP BY d ORDER BY d""",
        (case_id,),
    )
    series = [
        {
            "day": r["d"],
            "count": r["c"],
            "in_count": r["in_c"],
            "out_count": r["out_c"],
            "amount": round(r["s"] or 0, 2),
            "in_amount": round(r["in_s"] or 0, 2),
            "out_amount": round(r["out_s"] or 0, 2),
        }
        for r in rows
    ]
    if limit_days is None:
        return series
    return series[-limit_days:]


def _bucket_distribution(case_id: int) -> list[dict]:
    buckets = [
        (0, 1000, "0-1千"),
        (1000, 5000, "1千-5千"),
        (5000, 10000, "5千-1万"),
        (10000, 50000, "1万-5万"),
        (50000, 100000, "5万-10万"),
        (100000, 500000, "10万-50万"),
        (500000, 1000000, "50万-100万"),
        (1000000, None, "100万以上"),
    ]
    out = []
    for lo, hi, label in buckets:
        if hi is None:
            row = db.query_one(
                f"SELECT COUNT(*) c, COALESCE(SUM(amount),0) s FROM flows WHERE case_id=? AND {ACTIVE} AND amount>=?",
                (case_id, lo),
            )
        else:
            row = db.query_one(
                f"SELECT COUNT(*) c, COALESCE(SUM(amount),0) s FROM flows WHERE case_id=? AND {ACTIVE} AND amount>=? AND amount<?",
                (case_id, lo, hi),
            )
        out.append({"label": label, "count": row["c"], "amount": round(row["s"], 2)})
    return out


def overview_data(case_id: int) -> dict:
    case = db.query_one("SELECT * FROM cases WHERE id = ?", (case_id,))
    if not case:
        raise ApiError("案件不存在", 404)

    agg = db.query_one(
        f"""SELECT COUNT(*) AS cnt, COALESCE(SUM(amount),0) AS total,
                   COALESCE(SUM(CASE WHEN {_IN} THEN amount ELSE 0 END),0) AS in_s,
                   COALESCE(SUM(CASE WHEN {_OUT} THEN amount ELSE 0 END),0) AS out_s,
                   COALESCE(SUM(CASE WHEN {_IN} THEN 1 ELSE 0 END),0) AS in_c,
                   COALESCE(SUM(CASE WHEN {_OUT} THEN 1 ELSE 0 END),0) AS out_c,
                   COALESCE(SUM(CASE WHEN {_UNKNOWN} THEN 1 ELSE 0 END),0) AS unk_c,
                   COALESCE(SUM(CASE WHEN {_UNKNOWN} THEN amount ELSE 0 END),0) AS unk_s,
                   COALESCE(AVG(amount),0) AS avg, COALESCE(MAX(amount),0) AS max,
                   COALESCE(MIN(amount),0) AS min,
                   MIN(tx_time) AS t0, MAX(tx_time) AS t1
            FROM flows WHERE case_id = ? AND {ACTIVE}""",
        (case_id,),
    )
    excluded = db.query_one(
        "SELECT COUNT(*) AS c FROM flows WHERE case_id = ? AND COALESCE(excluded,0)=1", (case_id,)
    )
    accounts = db.query_one(
        f"""SELECT COUNT(DISTINCT a) AS n FROM (
             SELECT payer_account a FROM flows WHERE case_id=? AND {ACTIVE} AND payer_account<>''
             UNION SELECT payee_account FROM flows WHERE case_id=? AND {ACTIVE} AND payee_account<>''
           )""",
        (case_id, case_id),
    )
    persons = db.query_one(
        f"""SELECT COUNT(DISTINCT a) AS n FROM (
             SELECT payer_name a FROM flows WHERE case_id=? AND {ACTIVE} AND payer_name<>''
             UNION SELECT payee_name FROM flows WHERE case_id=? AND {ACTIVE} AND payee_name<>''
           )""",
        (case_id, case_id),
    )
    top_out = db.query(
        f"""SELECT payer_name AS name, payer_account AS account,
                   COALESCE(SUM(amount),0) AS amount, COUNT(*) AS cnt
            FROM flows WHERE case_id=? AND {ACTIVE} AND payer_account<>''
            GROUP BY payer_account ORDER BY amount DESC LIMIT 10""",
        (case_id,),
    )
    top_in = db.query(
        f"""SELECT payee_name AS name, payee_account AS account,
                   COALESCE(SUM(amount),0) AS amount, COUNT(*) AS cnt
            FROM flows WHERE case_id=? AND {ACTIVE} AND payee_account<>''
            GROUP BY payee_account ORDER BY amount DESC LIMIT 10""",
        (case_id,),
    )
    summaries = db.query(
        f"""SELECT COALESCE(NULLIF(summary,''),'未标注') AS label, COUNT(*) AS cnt,
                   COALESCE(SUM(amount),0) AS amount
            FROM flows WHERE case_id=? AND {ACTIVE} GROUP BY label ORDER BY cnt DESC LIMIT 10""",
        (case_id,),
    )

    days = 0
    if agg["t0"] and agg["t1"]:
        try:
            d0 = datetime.strptime(agg["t0"][:10], "%Y-%m-%d")
            d1 = datetime.strptime(agg["t1"][:10], "%Y-%m-%d")
            days = max(1, (d1 - d0).days + 1)
        except ValueError:
            days = 0

    cnt = agg["cnt"] or 0
    in_amount = round(agg["in_s"], 2)
    out_amount = round(agg["out_s"], 2)
    net_amount = round(in_amount - out_amount, 2)
    return {
        "case": _row_to_case(case),
        "metrics": {
            "flow_count": cnt,
            "total_amount": round(agg["total"], 2),
            "in_amount": in_amount,
            "in_count": agg["in_c"] or 0,
            "out_amount": out_amount,
            "out_count": agg["out_c"] or 0,
            "net_amount": net_amount,
            "direction_unknown_count": agg["unk_c"] or 0,
            "direction_unknown_amount": round(agg["unk_s"], 2),
            "excluded_count": excluded["c"] if excluded else 0,
            "avg_amount": round(agg["avg"], 2),
            "max_amount": round(agg["max"], 2),
            "min_amount": round(agg["min"], 2),
            "account_count": accounts["n"],
            "person_count": persons["n"],
            "subject_count": case["id"] and db.query_one(
                "SELECT COUNT(*) c FROM subjects WHERE case_id=?", (case_id,))["c"],
            "start_time": agg["t0"],
            "end_time": agg["t1"],
            "days": days,
            "daily_avg_count": round(cnt / days, 1) if days else 0,
            "daily_avg_amount": round(agg["total"] / days, 2) if days else 0,
            "total_amount_label": human_money(agg["total"]),
        },
        "daily": _daily_series(case_id),
        "buckets": _bucket_distribution(case_id),
        "top_out": [
            {"name": r["name"], "account": r["account"], "amount": round(r["amount"], 2), "count": r["cnt"]}
            for r in top_out
        ],
        "top_in": [
            {"name": r["name"], "account": r["account"], "amount": round(r["amount"], 2), "count": r["cnt"]}
            for r in top_in
        ],
        "summaries": [
            {"label": r["label"], "count": r["cnt"], "amount": round(r["amount"], 2)} for r in summaries
        ],
    }


@route("GET", r"/api/cases/(?P<case_id>\d+)/overview")
def case_overview(ctx):
    return overview_data(int(ctx.params["case_id"]))


@route("GET", r"/api/cases/(?P<case_id>\d+)/workbench")
def workbench(ctx):
    """案件工作台：概览、数据/调证批次、主体、最近动态。"""
    case_id = int(ctx.params["case_id"])
    case = db.query_one("SELECT * FROM cases WHERE id = ?", (case_id,))
    if not case:
        raise ApiError("案件不存在", 404)
    overview = overview_data(case_id)

    batches = db.query(
        """SELECT b.*, (SELECT COUNT(*) FROM flows f WHERE f.batch_id=b.id) AS flow_count
           FROM import_batches b WHERE b.case_id=? ORDER BY b.id DESC LIMIT 10""",
        (case_id,),
    )
    batch_items = []
    for r in batches:
        item = dict(r)
        try:
            item["quality"] = json.loads(item.pop("quality_json") or "null")
        except json.JSONDecodeError:
            item["quality"] = None
        item.pop("mapping_json", None)
        item.pop("errors_json", None)
        batch_items.append(item)

    subjects = db.query(
        """SELECT s.*, (SELECT COUNT(*) FROM subject_accounts a WHERE a.subject_id=s.id) AS account_count
           FROM subjects s WHERE s.case_id=? ORDER BY s.id DESC LIMIT 10""",
        (case_id,),
    )
    subject_items = []
    for s in subjects:
        item = dict(s)
        item["role_label"] = constants.ROLE_MAP.get(item["role"], item["role"])
        item["kind_label"] = constants.KIND_MAP.get(item["kind"], item["kind"])
        subject_items.append(item)
    role_rows = db.query("SELECT role, COUNT(*) c FROM subjects WHERE case_id=? GROUP BY role", (case_id,))
    role_counts = [{"role": r["role"], "label": constants.ROLE_MAP.get(r["role"], r["role"]), "count": r["c"]}
                   for r in role_rows]
    role_counts.sort(key=lambda x: -x["count"])

    logs = db.query(
        "SELECT * FROM case_logs WHERE case_id=? ORDER BY id DESC LIMIT 15", (case_id,)
    )
    flag_rows = db.query(
        """SELECT COALESCE(NULLIF(flag,''),'') AS flag, COUNT(*) AS c, COALESCE(SUM(amount),0) AS s
           FROM flows WHERE case_id=? AND COALESCE(excluded,0)=0 GROUP BY flag""",
        (case_id,),
    )
    flags = {r["flag"] or "none": {"count": r["c"], "amount": round(r["s"], 2)} for r in flag_rows}
    excluded = db.query_one(
        "SELECT COUNT(*) AS c, COALESCE(SUM(amount),0) AS s FROM flows WHERE case_id=? AND COALESCE(excluded,0)=1",
        (case_id,),
    )

    return {
        "case": overview["case"],
        "metrics": overview["metrics"],
        "daily": _daily_series(case_id, limit_days=None),
        "batches": batch_items,
        "subjects": subject_items,
        "subject_total": db.query_one("SELECT COUNT(*) c FROM subjects WHERE case_id=?", (case_id,))["c"],
        "subject_roles": role_counts,
        "logs": [dict(r) for r in logs],
        "flags": flags,
        "excluded": {
            "count": excluded["c"] if excluded else 0,
            "amount": round(excluded["s"], 2) if excluded else 0,
        },
        "top_out": overview["top_out"],
        "top_in": overview["top_in"],
        "meta": {
            "roles": constants.ROLES,
            "kinds": constants.KINDS,
            "channels": constants.CHANNELS,
            "flags": constants.FLAGS,
            "completeness": constants.COMPLETENESS,
        },
    }


@route("GET", r"/api/meta")
def meta(ctx):
    return {
        "case_types": CASE_TYPES,
        "statuses": [{"value": k, "label": v} for k, v in STATUS_LABEL.items()],
        "roles": constants.ROLES,
        "kinds": constants.KINDS,
        "channels": constants.CHANNELS,
        "flags": constants.FLAGS,
        "completeness": constants.COMPLETENESS,
        "version": "1.1.0",
    }
