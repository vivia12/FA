"""报告：结构化内容生成 + 独立 HTML 渲染（可直接打印为 PDF）。"""
from __future__ import annotations

import html
import json
from datetime import datetime

import db
from server import ApiError
from services import analytics, cases
from util import human_money

KIND_LABEL = {
    "case": "案件综合分析报告",
    "trace": "资金去向追踪报告",
    "backflow": "资金回流分析报告",
    "bridge": "过桥中转分析报告",
    "frequency": "高频高额分析报告",
    "split": "打散归集分析报告",
    "cashmatch": "现金对敲分析报告",
}


def _metrics(items: list[tuple[str, object]]) -> dict:
    return {"type": "metrics", "items": [{"label": k, "value": v} for k, v in items]}


def _table(title: str, columns: list[str], rows: list[list], note: str = "") -> dict:
    return {"title": title, "type": "table", "columns": columns, "rows": rows, "note": note}


def _text(title: str, paragraphs: list[str]) -> dict:
    return {"title": title, "type": "text", "paragraphs": paragraphs}


def _money(v) -> str:
    if v is None:
        return "-"
    return f"{float(v):,.2f}"


def generate(case_id: int, kind: str, params: dict) -> dict:
    case = db.query_one("SELECT * FROM cases WHERE id=?", (case_id,))
    if not case:
        raise ApiError("案件不存在", 404)
    if kind not in KIND_LABEL:
        raise ApiError("不支持的报告类型")

    overview = cases.overview_data(case_id)
    sections: list[dict] = []
    subject = params.get("subject") or ""
    title = f"{case['name']} · {KIND_LABEL[kind]}"

    sections.append({
        "title": "一、案件基本情况",
        **_metrics([
            ("案件名称", case["name"]),
            ("案件编号", case["case_no"]),
            ("案件类型", case["case_type"]),
            ("办案单位/地区", case["region"] or "-"),
            ("流水笔数", f"{overview['metrics']['flow_count']} 笔"),
            ("交易总额(双向)", f"{_money(overview['metrics']['total_amount'])} 元"),
            ("流入合计", f"{_money(overview['metrics']['in_amount'])} 元"),
            ("流出合计", f"{_money(overview['metrics']['out_amount'])} 元"),
            ("净额(流入-流出)", f"{_money(overview['metrics']['net_amount'])} 元"),
            ("已排除分析", f"{overview['metrics'].get('excluded_count', 0)} 笔"),
            ("涉及账户", f"{overview['metrics']['account_count']} 个"),
            ("涉及人员", f"{overview['metrics']['person_count']} 人"),
            ("时间跨度", f"{overview['metrics']['start_time'] or '-'} 至 {overview['metrics']['end_time'] or '-'}"),
            ("生成时间", datetime.now().strftime("%Y-%m-%d %H:%M")),
        ]),
    })

    if kind in ("case", "frequency"):
        freq = analytics.frequency(case_id, "amount", 12)
        rows = [[
            i + 1, f"{x['name']}（{x['account']}）", _money(x["total"]), x["count"],
            _money(x["max_amount"]), _money(x["avg_amount"]), "/".join(x["tags"]) or "-",
        ] for i, x in enumerate(freq["items"][:12])]
        sections.append(_table("二、高频高额账户（按金额）",
                               ["序号", "账户", "交易总额(元)", "笔数", "单笔最大", "平均金额", "标签"], rows,
                               note="标签「高频/高额」取全案账户交易笔数与金额的 95 分位。"))

    if kind in ("case", "bridge"):
        br = analytics.bridge(case_id, limit=10)
        rows = [[
            i + 1, f"{x['name']}（{x['account']}）", _money(x["in_amount"]), _money(x["out_amount"]),
            f"{x['keep_ratio']}%", f"{x['throughput']}%", x["hours"], x["score"],
        ] for i, x in enumerate(br["items"])]
        sections.append(_table("三、过桥中转账户",
                               ["序号", "账户", "流入(元)", "流出(元)", "留存率", "过账率", "跨度(小时)", "评分"], rows,
                               note="过桥特征：大额流入后快速、近乎等额转出，留存率低。"))

    if kind in ("case", "split"):
        sp = analytics.split_aggregate(case_id, mode="split", limit=8)
        rows = [[i + 1, f"{x['name']}（{x['hub']}）", x["peer_count"], x["count"],
                 _money(x["total"]), _money(x["avg"]), f"{x['start']} ~ {x['end']}"]
                for i, x in enumerate(sp["items"])]
        sections.append(_table("四、打散转出行为", ["序号", "转出账户", "对手数", "笔数", "合计(元)", "户均(元)", "时间窗口"], rows))

        ag = analytics.split_aggregate(case_id, mode="aggregate", limit=8)
        rows = [[i + 1, f"{x['name']}（{x['hub']}）", x["peer_count"], x["count"],
                 _money(x["total"]), f"{x['start']} ~ {x['end']}"] for i, x in enumerate(ag["items"])]
        sections.append(_table("五、归集入账行为", ["序号", "收款账户", "来源数", "笔数", "合计(元)", "时间窗口"], rows))

    if kind in ("case", "cashmatch"):
        cm = analytics.cash_match(case_id, limit=8)
        rows = [[
            i + 1, f"{x['name_a']}（{x['account_a']}）", f"{x['name_b']}（{x['account_b']}）",
            _money(x["out_amount"]), _money(x["in_amount"]), f"{x['diff_ratio']}%",
            x["out_time"], x["in_time"],
        ] for i, x in enumerate(cm["items"])]
        sections.append(_table("六、现金对敲（等额反向）",
                               ["序号", "A 方", "B 方", "A→B 金额", "B→A 金额", "差额比例", "A→B 时间", "B→A 时间"], rows))

    if kind in ("case", "trace", "backflow") and subject:
        if kind == "trace":
            res = analytics.trace(case_id, subject, params.get("mode", "forward"),
                                  params.get("depth", 3), params.get("window_hours", 72))
            layers, edges = res.get("layers", []), res.get("edges", [])
            rows = [[e["level"], f"{e['source']} → {e['target']}", _money(e["amount"]), e["count"],
                     e.get("first_time") or "-"] for e in edges[:40]]
            sections.append(_table(f"{'七' if kind == 'case' else '二'}、资金路径（{('向下追踪' if params.get('mode') != 'backward' else '向上溯源')}）",
                                   ["层级", "路径", "金额(元)", "笔数", "最早时间"], rows))
            if res.get("seed"):
                sections.append(_text("路径说明", [
                    f"以 {res['seed'].get('name') or ''}（{res['seed'].get('account')}）为起点，"
                    f"按时间顺序{'向下追踪' if params.get('mode') != 'backward' else '向上溯源'} "
                    f"{params.get('depth', 3)} 层，时间窗口 {params.get('window_hours', 72)} 小时，"
                    f"共形成 {len(layers)} 个层级、{len(edges)} 条路径段。",
                ]))
        else:
            bf = analytics.backflow(case_id, subject, params.get("depth", 4), params.get("window_days", 30))
            rows = [[i + 1, p["path_label"], _money(p["amount"]), p["depth"], p["start_time"], p["end_time"]]
                    for i, p in enumerate(bf.get("paths", [])[:20])]
            sections.append(_table("七、资金回流路径", ["序号", "路径", "回流金额(元)", "层数", "开始时间", "结束时间"], rows,
                                   note=f"流出合计 {_money(bf['stats']['out_amount'])} 元，"
                                        f"回流合计 {_money(bf['stats']['back_amount'])} 元，"
                                        f"回流占比 {bf['stats']['back_ratio']}%。"))

    # 结论
    conclusions = _conclusions(case_id, overview, subject)
    sections.append(_text("八、分析结论与建议", conclusions))

    return {
        "kind": kind,
        "title": title,
        "subject": subject,
        "case": {
            "name": case["name"], "case_no": case["case_no"], "case_type": case["case_type"],
            "region": case["region"], "handler": case["handler"],
        },
        "summary": conclusions[0] if conclusions else "",
        "sections": sections,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def _conclusions(case_id: int, overview: dict, subject: str) -> list[str]:
    m = overview["metrics"]
    lines = [
        f"本案共导入有效资金流水 {m['flow_count']} 笔（已排除分析 {m.get('excluded_count', 0)} 笔），"
        f"交易总额（双向）{_money(m['total_amount'])} 元，其中流入 {_money(m.get('in_amount', 0))} 元、"
        f"流出 {_money(m.get('out_amount', 0))} 元、净额 {_money(m.get('net_amount', 0))} 元；"
        f"覆盖账户 {m['account_count']} 个、人员 {m['person_count']} 人，"
        f"时间跨度 {m['start_time'] or '-'} 至 {m['end_time'] or '-'}。",
    ]
    freq = analytics.frequency(case_id, "amount", 5)
    if freq["items"]:
        top = freq["items"][0]
        lines.append(
            f"资金集中度较高，账户 {top['name'] or top['account']}（{top['account']}）"
            f"交易总额 {_money(top['total'])} 元、共 {top['count']} 笔，建议优先核查其开户资料与交易背景。"
        )
    br = analytics.bridge(case_id, limit=3)
    if br["items"]:
        names = "、".join((x["name"] or x["account"]) for x in br["items"][:3])
        lines.append(f"识别到 {len(br['items'])} 个具备过桥中转特征的账户（{names}），其资金呈现"
                     "“快进快出、留存极低”的特点，符合洗钱资金转移手法。")
    cm = analytics.cash_match(case_id, limit=3)
    if cm["items"]:
        lines.append(f"发现 {cm['total']} 组等额反向交易，疑似现金对敲，建议结合取现记录与通信数据分析。")
    sp = analytics.split_aggregate(case_id, mode="split", limit=3)
    if sp["items"]:
        lines.append(f"发现 {sp['total']} 个账户存在打散转出行为（单窗口内对手数≥{sp['min_fanout']}），可用于还原资金分散路径。")
    if subject:
        bf = analytics.backflow(case_id, subject)
        if bf.get("paths"):
            lines.append(
                f"以 {subject} 为起点检测到 {bf['stats']['path_count']} 条资金回流路径，"
                f"回流金额 {_money(bf['stats']['back_amount'])} 元，占其流出总额的 {bf['stats']['back_ratio']}%，"
                "存在“资金闭环”嫌疑。"
            )
    else:
        top_account = freq["items"][0]["account"] if freq["items"] else None
        if top_account:
            bf = analytics.backflow(case_id, top_account)
            if bf.get("paths"):
                lines.append(
                    f"以资金规模最大的账户 {top_account} 为起点，检测到 {bf['stats']['path_count']} 条回流路径，"
                    f"回流金额 {_money(bf['stats']['back_amount'])} 元，建议围绕该账户深挖上下级关系。"
                )
    lines.append("建议后续补充：通话记录、社交关系、取现与 POS 消费数据，并对上述可疑账户开展延伸查询。")
    return lines


# ------------------------------------------------------------------ HTML
_CSS = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body { margin: 0; padding: 40px 56px; font-family: "Microsoft YaHei", "PingFang SC", system-ui, sans-serif;
       color: #1f2937; background: #fff; font-size: 13px; line-height: 1.7; }
h1 { font-size: 24px; text-align: center; margin: 0 0 6px; letter-spacing: 2px; }
.sub { text-align: center; color: #6b7280; margin-bottom: 28px; font-size: 12px; }
h2 { font-size: 15px; margin: 28px 0 12px; padding-left: 10px; border-left: 4px solid #1d4ed8; }
table { width: 100%; border-collapse: collapse; margin: 8px 0 12px; font-size: 12px; }
th, td { border: 1px solid #dbe0e6; padding: 6px 8px; text-align: left; }
th { background: #f1f5f9; font-weight: 600; color: #334155; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
.note { color: #6b7280; font-size: 11px; margin: -4px 0 16px; }
.metrics { display: grid; grid-template-columns: repeat(2, 1fr); gap: 0; border: 1px solid #dbe0e6; }
.metrics div { padding: 8px 12px; border-bottom: 1px solid #eef2f7; display: flex; gap: 12px; }
.metrics div span:first-child { color: #64748b; min-width: 92px; }
p { margin: 6px 0; text-indent: 2em; }
.footer { margin-top: 36px; text-align: right; color: #6b7280; font-size: 11px; }
@media print { body { padding: 18mm 16mm; } h2 { page-break-after: avoid; } table { page-break-inside: auto; } }
"""


def _esc(v) -> str:
    return html.escape("" if v is None else str(v))


def render_html(row) -> bytes:
    content = json.loads(row["content_json"] or "{}")
    case = content.get("case") or {}
    parts = [
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>",
        f"<title>{_esc(content.get('title') or row['title'])}</title>",
        f"<style>{_CSS}</style></head><body>",
        f"<h1>{_esc(content.get('title') or row['title'])}</h1>",
        f"<div class='sub'>案件编号：{_esc(case.get('case_no'))}　|　"
        f"案件类型：{_esc(case.get('case_type'))}　|　生成时间：{_esc(content.get('generated_at'))}</div>",
    ]
    for section in content.get("sections", []):
        if section.get("title"):
            parts.append(f"<h2>{_esc(section['title'])}</h2>")
        stype = section.get("type")
        if stype == "metrics":
            parts.append("<div class='metrics'>")
            for item in section["items"]:
                parts.append(f"<div><span>{_esc(item['label'])}</span><span>{_esc(item['value'])}</span></div>")
            parts.append("</div>")
        elif stype == "table":
            parts.append("<table><thead><tr>")
            for col in section["columns"]:
                parts.append(f"<th>{_esc(col)}</th>")
            parts.append("</tr></thead><tbody>")
            for tr in section["rows"]:
                parts.append("<tr>" + "".join(f"<td>{_esc(c)}</td>" for c in tr) + "</tr>")
            parts.append("</tbody></table>")
            if section.get("note"):
                parts.append(f"<div class='note'>{_esc(section['note'])}</div>")
        elif stype == "text":
            for p in section.get("paragraphs", []):
                parts.append(f"<p>{_esc(p)}</p>")
    parts.append("<div class='footer'>本报告由资金分析系统自动生成，仅供办案参考。</div></body></html>")
    return "\n".join(parts).encode("utf-8")
