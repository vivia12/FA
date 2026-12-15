"""辅助数据导入：电商店铺 / 电商订单 / 账户登录日志。

与资金流水导入分离：这三类是非流水数据，列更少、要求更简单。
复用 imports 的 TableSource / 表头检测 / 单元格清洗，按字段别名自动映射，
未识别列存入 extra_json 不丢字段。
"""
from __future__ import annotations

import json
import re

import db
from server import ApiError, route
from services.imports import (
    TableSource,
    _detect_header,
    _load_meta,
    _norm_header,
    _score_alias,
    _v,
    clean,
    parse_amount,
    parse_datetime,
    save_upload,
)

MAX_PREVIEW_ROWS = 8
INSERT_CHUNK = 1000

# ---------------------------------------------------------------- 字段定义
AUX_KINDS: dict[str, dict] = {
    "ecommerce_shop": {
        "label": "电商店铺",
        "table": "ecommerce_shops",
        "fields": [
            {"key": "platform", "label": "平台", "required": False,
             "aliases": ["平台", "店铺平台", "电商平台", "所属平台"]},
            {"key": "shop_account", "label": "店铺账号", "required": False,
             "aliases": ["店铺账号", "店铺帐号", "会员账号", "店铺会员号", "会员号", "hyzh", "店铺账户"]},
            {"key": "shop_name", "label": "店铺名称", "required": True,
             "aliases": ["店铺名称", "店铺名", "店名", "店铺"]},
            {"key": "owner_type", "label": "主体类型", "required": False,
             "aliases": ["主体类型", "店主类型", "店铺主体类型", "经营主体类型", "类型"]},
            {"key": "owner_name", "label": "店主/企业名", "required": False,
             "aliases": ["店主姓名", "店主", "主体姓名", "经营者", "企业名称", "店铺主体", "店主名称", "姓名", "店铺负责人"]},
            {"key": "owner_id_card", "label": "身份证号", "required": False,
             "aliases": ["身份证", "身份证号", "证件号", "店主身份证", "公民身份号码"]},
            {"key": "owner_uscc", "label": "统一社会信用代码", "required": False,
             "aliases": ["统一社会信用代码", "信用代码", "统一码", "uscc", "社会信用代码"]},
            {"key": "owner_anchor", "label": "归组锚点", "required": False,
             "aliases": ["归组锚点", "锚点键", "主体锚点", "分析归组锚点键", "锚点"]},
            {"key": "zfbid", "label": "支付宝用户ID", "required": False,
             "aliases": ["支付宝用户id", "支付宝用户ID", "支付宝账号", "支付宝id", "zfbid"]},
            {"key": "shop_complete", "label": "店铺完善度", "required": False,
             "aliases": ["店铺完善度", "完善度", "店铺状态", "店铺完整度", "店铺是否完善"]},
            {"key": "brand_like", "label": "是否仿品牌", "required": False,
             "aliases": ["店招像品牌", "仿品牌", "店招是否像品牌", "是否仿品牌", "品牌相似"]},
        ],
    },
    "ecommerce_trade": {
        "label": "电商订单",
        "table": "ecommerce_trades",
        "fields": [
            {"key": "platform", "label": "平台", "required": False, "aliases": ["平台", "店铺平台", "电商平台"]},
            {"key": "order_no", "label": "订单号", "required": True,
             "aliases": ["订单号", "支付订单号", "交易订单号", "商户订单号", "订单编号", "zfddh", "订单"]},
            {"key": "shop_account", "label": "店铺账号", "required": False,
             "aliases": ["店铺账号", "店铺帐号", "会员账号", "店铺会员号", "店铺账户"]},
            {"key": "shop_name", "label": "店铺名称", "required": False, "aliases": ["店铺名称", "店铺名", "店名"]},
            {"key": "owner_name", "label": "店主/企业名", "required": False,
             "aliases": ["店主姓名", "店主", "店铺主体", "店铺负责人", "主体姓名", "经营者"]},
            {"key": "owner_anchor", "label": "归组锚点", "required": False, "aliases": ["归组锚点", "锚点键", "主体锚点"]},
            {"key": "buyer_account", "label": "买家账号", "required": False,
             "aliases": ["买家账号", "买家帐号", "下单账号", "买家账户", "买家账户名"]},
            {"key": "buyer_name", "label": "买家/下单人", "required": False,
             "aliases": ["买家", "买家姓名", "下单人", "买家昵称", "买家名称"]},
            {"key": "payer_zfbid", "label": "付款支付宝ID", "required": False,
             "aliases": ["付款支付宝id", "付款支付宝用户id", "付款支付宝账号", "付款人支付宝id"]},
            {"key": "payer_name", "label": "实际付款人", "required": False,
             "aliases": ["付款人", "付款人姓名", "实际付款人", "支付人"]},
            {"key": "product_name", "label": "商品名称", "required": False,
             "aliases": ["商品名称", "商品", "商品名", "产品名称", "宝贝名称"]},
            {"key": "amount", "label": "订单金额", "required": True,
             "aliases": ["订单金额", "金额", "交易金额", "支付金额", "订单价格", "订单总金额"]},
            {"key": "trade_time", "label": "交易时间", "required": True,
             "aliases": ["交易时间", "下单时间", "支付时间", "创建时间", "订单时间", "交易日期"]},
            {"key": "status", "label": "订单状态", "required": False,
             "aliases": ["订单状态", "状态", "交易状态", "订单结果"]},
            {"key": "receiver_name", "label": "收货人", "required": False,
             "aliases": ["收货人", "收货人姓名", "收件人", "收件人姓名"]},
            {"key": "receiver_phone", "label": "收货电话", "required": False,
             "aliases": ["收货电话", "收货人电话", "收货手机号", "联系电话", "收件电话"]},
            {"key": "ship_address", "label": "收货地址", "required": False,
             "aliases": ["收货地址", "收件地址", "收货人地址", "收件人地址", "地址"]},
            {"key": "fund_flow_id", "label": "关联流水ID", "required": False,
             "aliases": ["关联流水id", "流水id", "资金流水id", "fund flow id", "关联流水"]},
        ],
    },
    "login": {
        "label": "账户登录日志",
        "table": "login_logs",
        "fields": [
            {"key": "login_account", "label": "登录账号", "required": True,
             "aliases": ["登录账号", "登录帐号", "账号", "登录账户", "dlzh", "登录名"]},
            {"key": "platform", "label": "平台", "required": False,
             "aliases": ["平台", "登录平台", "所属平台"]},
            {"key": "zfb_user_id", "label": "支付宝用户ID", "required": False,
             "aliases": ["支付宝用户id", "支付宝用户ID", "用户id", "用户ID", "zfbyhid", "yhid"]},
            {"key": "account_name", "label": "账户名", "required": False,
             "aliases": ["账户名", "账户名称", "账号名", "zhm", "姓名", "账户昵称"]},
            {"key": "ip", "label": "客户端IP", "required": False,
             "aliases": ["客户端ip", "ip", "ip地址", "登录ip", "khdip", "客户端IP", "登录ip地址"]},
            {"key": "login_time", "label": "登录时间", "required": True,
             "aliases": ["登录时间", "操作时间", "登录时刻", "操作发生时间", "czfssj", "时间", "登录日期"]},
            {"key": "device", "label": "设备", "required": False,
             "aliases": ["设备", "设备信息", "设备号", "设备标识"]},
            {"key": "location", "label": "登录地", "required": False,
             "aliases": ["登录地", "登录地点", "地区", "位置", "归属地", "登录地区"]},
        ],
    },
}


def _fields(kind: str) -> list[dict]:
    return AUX_KINDS[kind]["fields"]


def _match(headers: list[str], kind: str) -> dict[str, int]:
    headers_norm = [_norm_header(h) for h in headers]
    mapping: dict[str, int] = {}
    for field in _fields(kind):
        best_i, best_score = -1, 0
        for i, hn in enumerate(headers_norm):
            for alias in field["aliases"]:
                s = _score_alias(hn, _norm_header(alias))
                if s > best_score:
                    best_i, best_score = i, s
        if best_i >= 0 and best_score >= 500:
            mapping[field["key"]] = best_i
    return mapping


def _phone_key(value: str) -> str:
    v = clean(value)
    v = re.sub(r"\D", "", v)
    return v[-11:] if len(v) >= 7 else v


def _addr_key(value: str) -> str:
    v = clean(value)
    v = re.sub(r"[\s,，。;；、\-—/\\|]+", "", v)
    return v


# ---------------------------------------------------------------- 接口
@route("POST", r"/api/aux/upload")
def upload(ctx):
    filename = (ctx.arg("filename") or "upload.xlsx").strip()
    data = ctx.body
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise ApiError("没有收到文件内容")
    meta = save_upload(filename, bytes(data))
    meta.pop("path", None)
    return meta


@route("POST", r"/api/aux/preview")
def preview(ctx):
    body = ctx.json_body()
    token = (body.get("token") or "").strip()
    kind = (body.get("kind") or "").strip()
    if kind not in AUX_KINDS:
        raise ApiError("未知的辅助数据类型")
    meta = _load_meta(token)
    import pathlib

    path = db.DATA_DIR / "uploads" / (meta["token"] + pathlib.Path(meta["filename"]).suffix)
    src = TableSource(path, body.get("sheet"))
    rows = list(src.rows())
    if not rows:
        return {"headers": [], "header_row": 1, "mapping": {}, "samples": [], "note": "文件为空"}
    hidx = _detect_header(rows)
    headers = [clean(h) for h in rows[hidx]]
    mapping = _match(headers, kind)
    samples = []
    for row in rows[hidx + 1:]:
        samples.append([clean(_v(c)) for c in row[: max(1, len(headers))]])
        if len(samples) >= MAX_PREVIEW_ROWS:
            break
    missing = [f["label"] for f in _fields(kind) if f["required"] and f["key"] not in mapping]
    return {
        "headers": headers,
        "header_row": hidx + 1,
        "mapping": mapping,
        "samples": samples,
        "fields": [{"key": f["key"], "label": f["label"], "required": f["required"]} for f in _fields(kind)],
        "missing": missing,
    }


def _map_row(values: tuple, mapping: dict[str, int], kind: str) -> dict:
    out: dict[str, object] = {}
    for key, idx in mapping.items():
        if idx < len(values):
            out[key] = _v(values[idx])
    return out


@route("POST", r"/api/aux/commit")
def commit(ctx):
    body = ctx.json_body()
    case_id = int(body.get("case_id") or 0)
    if not db.query_one("SELECT id FROM cases WHERE id=?", (case_id,)):
        raise ApiError("案件不存在", 404)
    kind = (body.get("kind") or "").strip()
    if kind not in AUX_KINDS:
        raise ApiError("未知的辅助数据类型")
    token = (body.get("token") or "").strip()
    meta = _load_meta(token)
    import pathlib

    path = db.DATA_DIR / "uploads" / (meta["token"] + pathlib.Path(meta["filename"]).suffix)
    src = TableSource(path, body.get("sheet"))
    rows = list(src.rows())
    if not rows:
        raise ApiError("文件为空，没有可导入的数据")
    hidx = _detect_header(rows)
    headers = [clean(h) for h in rows[hidx]]
    mapping = body.get("mapping") or _match(headers, kind)
    if not isinstance(mapping, dict):
        mapping = {k: int(v) for k, v in (mapping or {}).items()}
    table = AUX_KINDS[kind]["table"]
    now = db.now()

    imported, skipped = 0, 0
    batch_rows: list[tuple] = []
    for row in rows[hidx + 1:]:
        rec = _map_row(tuple(row), mapping, kind)
        try:
            payload = _build_payload(case_id, kind, rec, meta["filename"], now)
        except ValueError:
            skipped += 1
            continue
        if payload is None:
            skipped += 1
            continue
        batch_rows.append(payload)
        if len(batch_rows) >= INSERT_CHUNK:
            imported += _insert(table, batch_rows)
            batch_rows = []
    if batch_rows:
        imported += _insert(table, batch_rows)

    db.execute(
        "INSERT INTO aux_batches(case_id, kind, filename, total_rows, imported_rows, skipped_rows, created_at) "
        "VALUES(?,?,?,?,?,?,?)",
        (case_id, kind, meta["filename"], max(0, imported + skipped), imported, skipped, now),
    )
    cases = __import__("services.cases", fromlist=["log"])
    cases.log(case_id, "导入辅助数据", f"{AUX_KINDS[kind]['label']}：{meta['filename']}（导入 {imported} 行）")
    return {"imported": imported, "skipped": skipped, "kind": kind, "label": AUX_KINDS[kind]["label"]}


def _build_payload(case_id: int, kind: str, rec: dict, source_file: str, now: str):
    known = {f["key"] for f in _fields(kind)}
    extra_json = json.dumps({k: v for k, v in rec.items() if k not in known and v}, ensure_ascii=False) or None

    def text(key):
        v = rec.get(key)
        return clean(v) if v is not None else None

    if kind == "ecommerce_shop":
        shop_name = text("shop_name")
        if not shop_name:
            raise ValueError("缺店铺名称")
        return (
            case_id, text("platform"), text("shop_account"), shop_name, text("owner_type"),
            text("owner_name"), text("owner_id_card"), text("owner_uscc"), text("owner_anchor"),
            text("zfbid"), text("shop_complete"),
            1 if _truthy(text("brand_like")) else 0,
            source_file, extra_json, now,
        )

    if kind == "ecommerce_trade":
        order_no = text("order_no")
        if not order_no:
            raise ValueError("缺订单号")
        amount = parse_amount(rec.get("amount")) or 0
        trade_time = parse_datetime(rec.get("trade_time"))
        phone = text("receiver_phone")
        addr = text("ship_address")
        return (
            case_id, text("platform"), order_no, text("shop_account"), text("shop_name"),
            text("owner_name"), text("owner_anchor"), text("buyer_account"), text("buyer_name"),
            text("payer_zfbid"), text("payer_name"), text("product_name"), amount,
            trade_time, text("status"), text("receiver_name"), phone,
            _phone_key(phone or ""), addr, _addr_key(addr or ""),
            _int(text("fund_flow_id")), source_file, extra_json, now,
        )

    if kind == "login":
        login_account = text("login_account")
        if not login_account:
            raise ValueError("缺登录账号")
        login_time = parse_datetime(rec.get("login_time"))
        if not login_time:
            raise ValueError("登录时间无效")
        return (
            case_id, login_account, text("platform"), text("zfb_user_id"), text("account_name"),
            text("ip"), login_time, text("device"), text("location"), source_file, extra_json, now,
        )
    return None


def _truthy(value) -> bool:
    if value is None:
        return False
    v = clean(str(value))
    return v in {"1", "是", "true", "yes", "y", "仿", "像", "仿品牌", "店招像品牌"}


def _int(value):
    try:
        return int(float(value)) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _insert(table: str, rows: list[tuple]) -> int:
    if table == "ecommerce_shops":
        cols = ("case_id,platform,shop_account,shop_name,owner_type,owner_name,owner_id_card,owner_uscc,"
                "owner_anchor,zfbid,shop_complete,brand_like,source_file,extra_json,created_at")
    elif table == "ecommerce_trades":
        cols = ("case_id,platform,order_no,shop_account,shop_name,owner_name,owner_anchor,buyer_account,"
                "buyer_name,payer_zfbid,payer_name,product_name,amount,trade_time,status,receiver_name,"
                "receiver_phone,receiver_phone_key,ship_address,ship_addr_key,fund_flow_id,source_file,"
                "extra_json,created_at")
    else:
        cols = ("case_id,login_account,platform,zfb_user_id,account_name,ip,login_time,device,location,"
                "source_file,extra_json,created_at")
    marks = ",".join("?" * len(rows[0]))
    db.executemany(f"INSERT INTO {table}({cols}) VALUES({marks})", rows)
    return len(rows)


@route("GET", r"/api/aux/records")
def records(ctx):
    case_id = _require_case(ctx)
    kind = (ctx.arg("kind") or "").strip()
    if kind not in AUX_KINDS:
        raise ApiError("未知的辅助数据类型")
    table = AUX_KINDS[kind]["table"]
    limit = min(500, ctx.arg_int("limit", 200))
    offset = max(0, ctx.arg_int("offset", 0))
    total = db.query_one(f"SELECT COUNT(*) c FROM {table} WHERE case_id=?", (case_id,))["c"]
    rows = db.query(f"SELECT * FROM {table} WHERE case_id=? ORDER BY id DESC LIMIT ? OFFSET ?", (case_id, limit, offset))
    return {"kind": kind, "label": AUX_KINDS[kind]["label"], "total": total, "items": [dict(r) for r in rows]}


@route("GET", r"/api/aux/status")
def status(ctx):
    case_id = _require_case(ctx)
    out = {}
    for kind, spec in AUX_KINDS.items():
        row = db.query_one(f"SELECT COUNT(*) c FROM {spec['table']} WHERE case_id=?", (case_id,))
        out[kind] = {"label": spec["label"], "count": row["c"] if row else 0}
    return {"kinds": out}


@route("DELETE", r"/api/aux/records")
def clear_records(ctx):
    case_id = _require_case(ctx)
    kind = (ctx.arg("kind") or "").strip()
    if kind not in AUX_KINDS:
        raise ApiError("未知的辅助数据类型")
    table = AUX_KINDS[kind]["table"]
    db.execute(f"DELETE FROM {table} WHERE case_id=?", (case_id,))
    db.execute("DELETE FROM aux_batches WHERE case_id=? AND kind=?", (case_id, kind))
    cases = __import__("services.cases", fromlist=["log"])
    cases.log(case_id, "清空辅助数据", AUX_KINDS[kind]["label"])
    return {"ok": True, "kind": kind}


def _require_case(ctx):
    case_id = ctx.arg_int("case_id")
    if not case_id:
        raise ApiError("请指定案件")
    if not db.query_one("SELECT id FROM cases WHERE id=?", (case_id,)):
        raise ApiError("案件不存在", 404)
    return case_id
