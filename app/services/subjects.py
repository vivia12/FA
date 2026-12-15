"""涉案主体库：人员 / 单位，及其关联账户（一人多卡、微信、支付宝）。"""
from __future__ import annotations

import db
from server import ApiError, route
from services import cases, constants
from util import clean, norm_account

_ROLE_KEYS = {k for k, _ in constants.ROLES}
_KIND_KEYS = {k for k, _ in constants.KINDS}
_CHANNEL_KEYS = {k for k, _ in constants.CHANNELS}


def _require_case(case_id: int) -> None:
    if not case_id or not db.query_one("SELECT 1 FROM cases WHERE id=?", (case_id,)):
        raise ApiError("案件不存在或未选择案件", 400)


def _valid_role(value, default="other"):
    value = str(value or "").strip()
    return value if value in _ROLE_KEYS else default


def _valid_kind(value, default="person"):
    value = str(value or "").strip()
    return value if value in _KIND_KEYS else default


def _valid_channel(value, default="bank"):
    value = str(value or "").strip()
    return value if value in _CHANNEL_KEYS else default


def guess_channel(account: str) -> str:
    a = (account or "").lower()
    if "@wx.tenpay.com" in a or a.startswith("wx") or "wxid_" in a:
        return "wechat"
    if "alipay" in a or "支付宝" in a:
        return "alipay"
    if a.isdigit() and len(a) >= 12:
        return "bank"
    return "other"


def _account_items(case_id: int) -> list[dict]:
    rows = db.query(
        "SELECT * FROM subject_accounts WHERE case_id=? ORDER BY id", (case_id,)
    )
    out = []
    for r in rows:
        item = dict(r)
        item["channel_label"] = constants.CHANNEL_MAP.get(item["channel"], item["channel"])
        out.append(item)
    return out


@route("GET", r"/api/subjects")
def list_subjects(ctx):
    case_id = ctx.arg_int("case_id")
    _require_case(case_id)
    q = (ctx.arg("q") or "").strip()
    role = (ctx.arg("role") or "").strip()
    sql = "SELECT * FROM subjects WHERE case_id=?"
    params: list = [case_id]
    if q:
        sql += " AND (name LIKE ? OR COALESCE(id_no,'') LIKE ? OR COALESCE(phone,'') LIKE ?)"
        like = f"%{q}%"
        params += [like, like, like]
    if role:
        sql += " AND role=?"
        params.append(role)
    sql += " ORDER BY id DESC"
    accounts = _account_items(case_id)
    by_subject: dict[int, list] = {}
    for acc in accounts:
        by_subject.setdefault(acc["subject_id"], []).append(acc)
    items = []
    for r in db.query(sql, tuple(params)):
        item = dict(r)
        item["role_label"] = constants.ROLE_MAP.get(item["role"], item["role"])
        item["kind_label"] = constants.KIND_MAP.get(item["kind"], item["kind"])
        item["accounts"] = by_subject.get(item["id"], [])
        item["account_count"] = len(item["accounts"])
        items.append(item)
    role_rows = db.query(
        "SELECT role, COUNT(*) c FROM subjects WHERE case_id=? GROUP BY role", (case_id,)
    )
    roles = [{"role": r["role"], "label": constants.ROLE_MAP.get(r["role"], r["role"]), "count": r["c"]}
             for r in role_rows]
    return {"items": items, "total": len(items), "roles": roles}


@route("GET", r"/api/subjects/(?P<subject_id>\d+)")
def get_subject(ctx):
    subject_id = int(ctx.params["subject_id"])
    row = db.query_one("SELECT * FROM subjects WHERE id=?", (subject_id,))
    if not row:
        raise ApiError("主体不存在", 404)
    accounts = [a for a in _account_items(row["case_id"]) if a["subject_id"] == subject_id]
    item = dict(row)
    item["role_label"] = constants.ROLE_MAP.get(item["role"], item["role"])
    item["kind_label"] = constants.KIND_MAP.get(item["kind"], item["kind"])
    item["accounts"] = accounts
    item["account_count"] = len(accounts)
    return {"item": item}


@route("GET", r"/api/subjects/map")
def subject_map(ctx):
    case_id = ctx.arg_int("case_id")
    _require_case(case_id)
    rows = db.query(
        """SELECT a.account, s.id, s.name, s.role, s.kind
           FROM subject_accounts a JOIN subjects s ON s.id = a.subject_id
           WHERE a.case_id=?""",
        (case_id,),
    )
    mapping = {}
    for r in rows:
        mapping[r["account"]] = {
            "id": r["id"], "name": r["name"], "role": r["role"],
            "role_label": constants.ROLE_MAP.get(r["role"], r["role"]),
            "kind": r["kind"], "kind_label": constants.KIND_MAP.get(r["kind"], r["kind"]),
        }
    return {"map": mapping}


def _validate_account(case_id: int, account: str, subject_id: int | None = None) -> str:
    acct = norm_account(account)
    if not acct:
        raise ApiError("账号不能为空")
    existing = db.query_one(
        "SELECT a.subject_id, s.name FROM subject_accounts a LEFT JOIN subjects s ON s.id=a.subject_id "
        "WHERE a.case_id=? AND a.account=?", (case_id, acct),
    )
    if existing and existing["subject_id"] != subject_id:
        raise ApiError(f"账号 {acct} 已在主体库中（{existing['name'] or '其他主体'}）")
    return acct


@route("POST", r"/api/subjects")
def create_subject(ctx):
    body = ctx.json_body()
    case_id = int(body.get("case_id") or 0)
    _require_case(case_id)
    name = str(body.get("name") or "").strip()
    if not name:
        raise ApiError("主体名称不能为空")

    # 先整体校验账户，再一次性写入，避免校验失败留下孤立主体
    accounts_in = []
    seen: set[str] = set()
    for acc in body.get("accounts") or []:
        if isinstance(acc, str):
            acc = {"account": acc}
        account = _validate_account(case_id, acc.get("account"), None)
        if account in seen:
            continue
        seen.add(account)
        accounts_in.append((account, acc))

    ts = db.now()
    conn = db.connect()
    with conn:
        cur = conn.execute(
            """INSERT INTO subjects(case_id, name, kind, role, id_no, phone, remark, created_at, updated_at)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (case_id, name[:64], _valid_kind(body.get("kind")), _valid_role(body.get("role")),
             str(body.get("id_no") or "").strip()[:32], str(body.get("phone") or "").strip()[:32],
             str(body.get("remark") or "").strip()[:300], ts, ts),
        )
        subject_id = cur.lastrowid
        for account, acc in accounts_in:
            conn.execute(
                """INSERT INTO subject_accounts(case_id, subject_id, account, channel, bank, label, note, created_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (case_id, subject_id, account, _valid_channel(acc.get("channel"), guess_channel(account)),
                 str(acc.get("bank") or "").strip()[:64], str(acc.get("label") or "").strip()[:64],
                 str(acc.get("note") or "").strip()[:200], ts),
            )
    added = len(accounts_in)
    cases.log(case_id, "新增主体", f"{name}（{constants.ROLE_MAP.get(_valid_role(body.get('role')), '其他')}），账户 {added} 个")
    return {"id": subject_id, "accounts": added}


@route("POST", r"/api/subjects/(?P<subject_id>\d+)/accounts")
def add_account(ctx):
    subject_id = int(ctx.params["subject_id"])
    row = db.query_one("SELECT * FROM subjects WHERE id=?", (subject_id,))
    if not row:
        raise ApiError("主体不存在", 404)
    body = ctx.json_body()
    account = _validate_account(row["case_id"], body.get("account"), subject_id)
    db.execute(
        """INSERT INTO subject_accounts(case_id, subject_id, account, channel, bank, label, note, created_at)
           VALUES(?,?,?,?,?,?,?,?)""",
        (row["case_id"], subject_id, account, _valid_channel(body.get("channel"), guess_channel(account)),
         str(body.get("bank") or "").strip()[:64], str(body.get("label") or "").strip()[:64],
         str(body.get("note") or "").strip()[:200], db.now()),
    )
    db.execute("UPDATE subjects SET updated_at=? WHERE id=?", (db.now(), subject_id))
    cases.log(row["case_id"], "主体添加账户", f"{row['name']}：{account}")
    return {"ok": True}


@route("DELETE", r"/api/subjects/accounts/(?P<account_id>\d+)")
def remove_account(ctx):
    row = db.query_one("SELECT * FROM subject_accounts WHERE id=?", (int(ctx.params["account_id"]),))
    if not row:
        raise ApiError("账户不存在", 404)
    db.execute("DELETE FROM subject_accounts WHERE id=?", (row["id"],))
    cases.log(row["case_id"], "主体移除账户", row["account"])
    return {"ok": True}


@route("PATCH", r"/api/subjects/(?P<subject_id>\d+)")
def update_subject(ctx):
    subject_id = int(ctx.params["subject_id"])
    row = db.query_one("SELECT * FROM subjects WHERE id=?", (subject_id,))
    if not row:
        raise ApiError("主体不存在", 404)
    body = ctx.json_body()
    fields, params = [], []
    if "name" in body:
        name = str(body["name"] or "").strip()
        if not name:
            raise ApiError("主体名称不能为空")
        fields.append("name = ?")
        params.append(name[:64])
    if "kind" in body:
        fields.append("kind = ?")
        params.append(_valid_kind(body["kind"]))
    if "role" in body:
        fields.append("role = ?")
        params.append(_valid_role(body["role"]))
    for key, limit in (("id_no", 32), ("phone", 32), ("remark", 300)):
        if key in body:
            fields.append(f"{key} = ?")
            params.append(str(body[key] or "").strip()[:limit])
    if not fields:
        raise ApiError("没有需要更新的字段")
    fields.append("updated_at = ?")
    params.append(db.now())
    params.append(subject_id)
    db.execute(f"UPDATE subjects SET {', '.join(fields)} WHERE id=?", tuple(params))
    cases.log(row["case_id"], "修改主体", row["name"])
    return {"ok": True}


@route("DELETE", r"/api/subjects/(?P<subject_id>\d+)")
def delete_subject(ctx):
    row = db.query_one("SELECT * FROM subjects WHERE id=?", (int(ctx.params["subject_id"]),))
    if not row:
        raise ApiError("主体不存在", 404)
    db.execute("DELETE FROM subjects WHERE id=?", (row["id"],))
    cases.log(row["case_id"], "删除主体", row["name"])
    return {"ok": True}


@route("GET", r"/api/subjects/suggest")
def suggest_subjects(ctx):
    """从流水里找尚未入库的高频账户，供一键加入主体库。"""
    case_id = ctx.arg_int("case_id")
    _require_case(case_id)
    limit = min(100, max(1, ctx.arg_int("limit", 20)))
    rows = db.query(
        f"""SELECT account, MAX(name) AS name, COUNT(*) AS cnt, SUM(amount) AS amount
            FROM (
              SELECT payer_account AS account, COALESCE(NULLIF(payer_name,''), payer_account) AS name, amount
                FROM flows WHERE case_id=? AND {cases.ACTIVE} AND payer_account<>''
              UNION ALL
              SELECT payee_account, COALESCE(NULLIF(payee_name,''), payee_account), amount
                FROM flows WHERE case_id=? AND {cases.ACTIVE} AND payee_account<>''
            )
            WHERE account NOT IN (SELECT account FROM subject_accounts WHERE case_id=?)
            GROUP BY account ORDER BY amount DESC LIMIT ?""",
        (case_id, case_id, case_id, limit),
    )
    return {
        "items": [
            {
                "account": r["account"], "name": r["name"] or r["account"],
                "count": r["cnt"], "amount": round(r["amount"] or 0, 2),
                "channel": guess_channel(r["account"]),
            }
            for r in rows
        ]
    }


@route("POST", r"/api/subjects/from-flows")
def subjects_from_flows(ctx):
    body = ctx.json_body()
    case_id = int(body.get("case_id") or 0)
    _require_case(case_id)
    accounts = body.get("accounts") or []
    if not isinstance(accounts, list) or not accounts:
        raise ApiError("请选择要加入主体库的账户")
    names = body.get("names") or {}
    ts = db.now()
    created = 0
    skipped = 0
    for raw in accounts:
        if isinstance(raw, dict):
            account_raw = raw.get("account")
            name = raw.get("name")
        else:
            account_raw = raw
            name = names.get(str(raw)) if isinstance(names, dict) else None
        account = norm_account(account_raw)
        if not account:
            continue
        exists = db.query_one(
            "SELECT 1 FROM subject_accounts WHERE case_id=? AND account=?", (case_id, account)
        )
        if exists:
            skipped += 1
            continue
        if not name:
            row = db.query_one(
                f"""SELECT name FROM (
                      SELECT payer_name AS name FROM flows WHERE case_id=? AND {cases.ACTIVE} AND payer_account=? AND COALESCE(payer_name,'')<>''
                      UNION ALL
                      SELECT payee_name FROM flows WHERE case_id=? AND {cases.ACTIVE} AND payee_account=? AND COALESCE(payee_name,'')<>''
                    ) LIMIT 1""",
                (case_id, account, case_id, account),
            )
            name = row["name"] if row else account
        subject_id = db.execute(
            """INSERT INTO subjects(case_id, name, kind, role, id_no, phone, remark, created_at, updated_at)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (case_id, str(name)[:64], "person", "other", "", "", "由流水账户一键加入", ts, ts),
        )
        db.execute(
            """INSERT INTO subject_accounts(case_id, subject_id, account, channel, bank, label, note, created_at)
               VALUES(?,?,?,?,?,?,?,?)""",
            (case_id, subject_id, account, guess_channel(account), "", "", "", ts),
        )
        created += 1
    if created:
        cases.log(case_id, "从流水加入主体", f"新增 {created} 个主体，跳过 {skipped} 个")
    return {"created": created, "skipped": skipped}
