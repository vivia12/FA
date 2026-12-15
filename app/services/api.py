"""API 路由注册：把各服务模块挂到 HTTP 层。"""
from __future__ import annotations

import db
from server import ApiError, route
from services import analytics, auxdata, cases, flows, imports, reports, subjects  # noqa: F401


@route("GET", r"/api/health")
def health(ctx):
    return {
        "ok": True,
        "db": str(db.DB_PATH),
        "cases": db.query_one("SELECT COUNT(*) c FROM cases")["c"],
        "flows": db.query_one("SELECT COUNT(*) c FROM flows")["c"],
    }


def _require_case(ctx) -> int:
    case_id = ctx.arg_int("case_id")
    if not case_id or not db.query_one("SELECT 1 FROM cases WHERE id=?", (case_id,)):
        raise ApiError("案件不存在或未选择案件", 400)
    return case_id


# ------------------------------------------------------------------ 资金流图
@route("GET", r"/api/graph")
def graph(ctx):
    case_id = _require_case(ctx)
    seed = (ctx.arg("seed") or "").strip()
    view = (ctx.arg("view") or "account").strip()
    subject_id = ctx.arg_int("subject_id") or None
    if view != "subject" and not subject_id and not seed:
        raise ApiError("请指定分析对象（账号或姓名）")
    return analytics.build_graph(
        case_id,
        seed,
        ctx.arg("seed_type") or "account",
        depth=ctx.arg_int("depth", 2),
        direction=ctx.arg("direction") or "both",
        min_amount=ctx.arg_float("min_amount", 0) or 0,
        start=ctx.arg("start") or None,
        end=(ctx.arg("end") or "")[:10] + " 23:59:59" if ctx.arg("end") else None,
        min_edge=ctx.arg_float("min_edge", 0) or 0,
        source_type=(ctx.arg("source_type") or "").strip() or None,
        channel=(ctx.arg("channel") or "").strip() or None,
        keyword=(ctx.arg("keyword") or "").strip() or None,
        flag=(ctx.arg("flag") or "").strip() or None,
        only_subjects=ctx.arg_bool("only_subjects", False),
        view=view,
        subject_id=subject_id,
        max_peers=ctx.arg_int("max_peers", 40),
    )


# ------------------------------------------------------------------ 分析
@route("GET", r"/api/analysis/trace")
def trace(ctx):
    case_id = _require_case(ctx)
    return analytics.trace(
        case_id,
        (ctx.arg("seed") or "").strip(),
        mode=ctx.arg("mode") or "forward",
        depth=ctx.arg_int("depth", 3),
        window_hours=ctx.arg_int("window_hours", 72),
        min_amount=ctx.arg_float("min_amount", 0) or 0,
        max_nodes_per_level=ctx.arg_int("max_nodes", 25),
    )


@route("GET", r"/api/analysis/backflow")
def backflow(ctx):
    case_id = _require_case(ctx)
    return analytics.backflow(
        case_id,
        (ctx.arg("seed") or "").strip(),
        depth=ctx.arg_int("depth", 6),
        window_days=ctx.arg_int("window_days", 30),
        min_amount=ctx.arg_float("min_amount", 0) or 0,
        max_paths=ctx.arg_int("max_paths", 30),
    )


@route("GET", r"/api/analysis/bridge")
def bridge(ctx):
    case_id = _require_case(ctx)
    return analytics.bridge(
        case_id,
        min_in=ctx.arg_float("min_in", 50000) or 0,
        max_keep_ratio=ctx.arg_float("max_keep_ratio", 0.15) or 0,
        window_hours=ctx.arg_int("window_hours", 48),
        limit=ctx.arg_int("limit", 50),
    )


@route("GET", r"/api/analysis/frequency")
def frequency(ctx):
    case_id = _require_case(ctx)
    return analytics.frequency(case_id, ctx.arg("metric") or "count", ctx.arg_int("limit", 50))


@route("GET", r"/api/analysis/split")
def split(ctx):
    case_id = _require_case(ctx)
    return analytics.split_aggregate(
        case_id,
        mode=ctx.arg("mode") or "split",
        window_days=ctx.arg_int("window_days", 7),
        min_fanout=ctx.arg_int("min_fanout", 5),
        min_amount=ctx.arg_float("min_amount", 1000) or 0,
        limit=ctx.arg_int("limit", 30),
    )


@route("GET", r"/api/analysis/cashmatch")
def cashmatch(ctx):
    case_id = _require_case(ctx)
    return analytics.cash_match(
        case_id,
        window_hours=ctx.arg_int("window_hours", 72),
        tolerance=ctx.arg_float("tolerance", 0.05) or 0,
        min_amount=ctx.arg_float("min_amount", 5000) or 0,
        limit=ctx.arg_int("limit", 50),
    )


@route("GET", r"/api/analysis/commission")
def commission(ctx):
    case_id = _require_case(ctx)
    return analytics.commission(
        case_id,
        window_hours=ctx.arg_float("window_hours", 24) or 24,
        min_samples=ctx.arg_int("min_samples", 3),
        ratio_tolerance=ctx.arg_float("ratio_tolerance", 0.1) or 0,
        min_inflow=ctx.arg_float("min_inflow", 1000) or 0,
        limit=ctx.arg_int("limit", 50),
    )


@route("GET", r"/api/analysis/foreign")
def foreign_consumption(ctx):
    case_id = _require_case(ctx)
    return analytics.foreign_consumption(
        case_id,
        min_foreign_count=ctx.arg_int("min_foreign_count", 2),
        min_foreign_countries=ctx.arg_int("min_foreign_countries", 1),
        min_foreign_ratio=ctx.arg_float("min_foreign_ratio", 5) or 0,
        start=ctx.arg("start") or None,
        end=(ctx.arg("end") or "")[:10] + " 23:59:59" if ctx.arg("end") else None,
        limit=ctx.arg_int("limit", 50),
    )


@route("GET", r"/api/analysis/cardprobe")
def card_probe(ctx):
    case_id = _require_case(ctx)
    return analytics.card_probe(
        case_id,
        probe_max=ctx.arg_float("probe_max", 1.0) or 0,
        window_hours=ctx.arg_float("window_hours", 72) or 72,
        min_follow_amount=ctx.arg_float("min_follow_amount", 5000) or 0,
        limit=ctx.arg_int("limit", 50),
    )


@route("GET", r"/api/analysis/ecommerce")
def ecommerce_cross(ctx):
    case_id = _require_case(ctx)
    return analytics.ecommerce_cross(
        case_id,
        address_min_orders=ctx.arg_int("address_min_orders", 3),
        limit=ctx.arg_int("limit", 50),
    )


@route("GET", r"/api/analysis/login")
def login_anomaly(ctx):
    case_id = _require_case(ctx)
    return analytics.login_anomaly(
        case_id,
        min_ip_accounts=ctx.arg_int("min_ip_accounts", 3),
        min_account_ips=ctx.arg_int("min_account_ips", 3),
        night_start=ctx.arg_int("night_start", 0),
        night_end=ctx.arg_int("night_end", 6),
        limit=ctx.arg_int("limit", 50),
    )


@route("GET", r"/api/analysis/account")
def account(ctx):
    case_id = _require_case(ctx)
    account_no = (ctx.arg("account") or "").strip()
    if not account_no:
        raise ApiError("请指定账号")
    return analytics.account_profile(case_id, account_no)


@route("GET", r"/api/analysis/ranking")
def ranking(ctx):
    case_id = _require_case(ctx)
    return analytics.account_ranking(case_id, ctx.arg("sort") or "amount", ctx.arg_int("limit", 50))


# ------------------------------------------------------------------ 报告
@route("GET", r"/api/reports")
def list_reports(ctx):
    case_id = ctx.arg_int("case_id")
    rows = db.query(
        "SELECT id, case_id, kind, title, subject, summary, created_at FROM reports "
        "WHERE case_id=? ORDER BY id DESC LIMIT 100",
        (case_id,),
    )
    return {"items": [dict(r) for r in rows]}


@route("POST", r"/api/reports")
def create_report(ctx):
    body = ctx.json_body()
    case_id = int(body.get("case_id") or 0)
    kind = str(body.get("kind") or "case")
    params = body.get("params") or {}
    item = reports.generate(case_id, kind, params)
    report_id = db.execute(
        """INSERT INTO reports(case_id, kind, title, subject, summary, content_json, created_at)
           VALUES(?,?,?,?,?,?,?)""",
        (
            case_id,
            kind,
            item["title"],
            item.get("subject") or "",
            item.get("summary") or "",
            __import__("json").dumps(item, ensure_ascii=False),
            db.now(),
        ),
    )
    cases.log(case_id, "生成报告", item["title"])
    return {"id": report_id, "item": item}


@route("GET", r"/api/reports/(?P<report_id>\d+)")
def get_report(ctx):
    row = db.query_one("SELECT * FROM reports WHERE id=?", (int(ctx.params["report_id"]),))
    if not row:
        raise ApiError("报告不存在", 404)
    import json

    data = dict(row)
    data["content"] = json.loads(data.pop("content_json") or "{}")
    return {"item": data}


@route("DELETE", r"/api/reports/(?P<report_id>\d+)")
def delete_report(ctx):
    db.execute("DELETE FROM reports WHERE id=?", (int(ctx.params["report_id"]),))
    return {"ok": True}


@route("GET", r"/api/reports/(?P<report_id>\d+)/html")
def report_html(ctx):
    row = db.query_one("SELECT * FROM reports WHERE id=?", (int(ctx.params["report_id"]),))
    if not row:
        raise ApiError("报告不存在", 404)
    return reports.render_html(row)


# ------------------------------------------------------------------ 设置与演示数据
@route("GET", r"/api/settings")
def get_settings(ctx):
    import json

    raw = db.setting_get("settings", "{}")
    return {"settings": json.loads(raw or "{}"), "data_dir": str(db.DATA_DIR)}


@route("POST", r"/api/settings")
def save_settings(ctx):
    import json

    body = ctx.json_body()
    db.setting_set("settings", json.dumps(body.get("settings") or {}, ensure_ascii=False))
    return {"ok": True}


@route("POST", r"/api/demo/load")
def load_demo(ctx):
    from services import demo

    return demo.ensure_demo_case(force=bool((ctx.body or {}).get("force")) if isinstance(ctx.body, dict) else False)
