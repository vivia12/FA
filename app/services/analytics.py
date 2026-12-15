"""资金分析算法：资金流图、时间递推/逆推、资金回流、过桥中转、
高频高额、打散归集、现金对敲、账户画像。

所有函数只依赖 SQLite 与标准库；数据量级按数十万至百万笔流水设计，
通过索引 + LIMIT + 分层收敛控制单次计算量。
"""
from __future__ import annotations

import bisect
import statistics
from collections import defaultdict, deque
from datetime import datetime

import db
from services.constants import FOREIGN_COUNTRIES, FOREIGN_GENERIC, KIND_MAP, ROLE_MAP
from util import hours_between, safe_div

MAX_NODES = 260
MAX_EDGES = 900


def _epoch(ts: str) -> float:
    """'YYYY-MM-DD HH:MM:SS' -> 秒级时间戳；解析失败返回 0。"""
    try:
        return datetime.strptime(ts[:19], "%Y-%m-%d %H:%M:%S").timestamp()
    except (ValueError, TypeError):
        return 0.0


# ------------------------------------------------------------------ 通用
def _acct_key(account: str, name: str) -> str:
    a = (account or "").strip()
    if a:
        return a
    n = (name or "").strip()
    return ("~" + n) if n else ""


def _node(account: str, name: str, **extra) -> dict:
    node = {
        "id": _acct_key(account, name),
        "account": account or "",
        "name": name or "",
    }
    node.update(extra)
    return node


def _time_filter(start: str | None, end: str | None, params: list, alias: str = "") -> str:
    prefix = (alias + ".") if alias else ""
    sql = ""
    if start:
        sql += f" AND {prefix}tx_time >= ?"
        params.append(start)
    if end:
        sql += f" AND {prefix}tx_time <= ?"
        params.append(end)
    return sql


def resolve_seed(case_id: int, seed: str, seed_type: str = "account") -> dict | None:
    """把用户输入解析成唯一的起始主体。"""
    seed = (seed or "").strip()
    if not seed:
        return None
    if seed_type == "person":
        row = db.query_one(
            """SELECT COUNT(*) c, SUM(amount) s FROM (
                 SELECT amount FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND (payer_name=? OR payee_name=?)
               )""",
            (case_id, seed, seed),
        )
        if row and row["c"]:
            acct = db.query_one(
                """SELECT a, nm FROM (
                     SELECT payer_account a, payer_name nm, COUNT(*) c FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payer_name=? AND payer_account<>'' GROUP BY a
                     UNION ALL
                     SELECT payee_account, payee_name, COUNT(*) FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payee_name=? AND payee_account<>'' GROUP BY payee_account
                   ) ORDER BY c DESC LIMIT 1""",
                (case_id, seed, case_id, seed),
            )
            return _node(acct["a"] if acct else "", seed, count=row["c"], amount=round(row["s"] or 0, 2))

    row = db.query_one(
        """SELECT nm, c, s FROM (
             SELECT MAX(NULLIF(payer_name,'')) nm, COUNT(*) c, SUM(amount) s
               FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payer_account=? 
             UNION ALL
             SELECT MAX(NULLIF(payee_name,'')), COUNT(*), SUM(amount)
               FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payee_account=?
           ) ORDER BY c DESC LIMIT 1""",
        (case_id, seed, case_id, seed),
    )
    if row and row["c"]:
        return _node(seed, row["nm"] or "", count=row["c"], amount=round(row["s"] or 0, 2))

    # 允许用姓名/模糊匹配
    row = db.query_one(
        """SELECT a, nm, c FROM (
             SELECT payer_account a, MAX(payer_name) nm, COUNT(*) c FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND (payer_account LIKE ? OR payer_name LIKE ?) AND payer_account<>''
              GROUP BY payer_account
             UNION ALL
             SELECT payee_account, MAX(payee_name), COUNT(*) FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND (payee_account LIKE ? OR payee_name LIKE ?) AND payee_account<>''
              GROUP BY payee_account
           ) ORDER BY c DESC LIMIT 1""",
        (case_id, f"%{seed}%", f"%{seed}%", case_id, f"%{seed}%", f"%{seed}%"),
    )
    if row and row["a"]:
        return _node(row["a"], row["nm"] or seed, count=row["c"])
    return None


def _node_totals(case_id: int, accounts: list[str]) -> dict:
    if not accounts:
        return {}
    marks = ",".join("?" * len(accounts))
    out = defaultdict(lambda: {"in_amount": 0.0, "in_count": 0, "out_amount": 0.0, "out_count": 0})
    for r in db.query(
        f"""SELECT payee_account AS a, SUM(amount) s, COUNT(*) c FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payee_account IN ({marks}) GROUP BY payee_account""",
        tuple([case_id] + accounts),
    ):
        out[r["a"]]["in_amount"] = round(r["s"] or 0, 2)
        out[r["a"]]["in_count"] = r["c"]
    for r in db.query(
        f"""SELECT payer_account AS a, SUM(amount) s, COUNT(*) c FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payer_account IN ({marks}) GROUP BY payer_account""",
        tuple([case_id] + accounts),
    ):
        out[r["a"]]["out_amount"] = round(r["s"] or 0, 2)
        out[r["a"]]["out_count"] = r["c"]
    return out


# ------------------------------------------------------------------ 资金流图
def _subject_map(case_id: int) -> dict[str, dict]:
    """account -> subject info（同一主体可有多个账户）。"""
    rows = db.query(
        """SELECT a.account, s.id AS subject_id, s.name, s.role, s.kind
           FROM subject_accounts a JOIN subjects s ON s.id = a.subject_id
           WHERE a.case_id=?""",
        (case_id,),
    )
    return {
        r["account"]: {"subject_id": r["subject_id"], "name": r["name"],
                       "role": r["role"], "kind": r["kind"]}
        for r in rows
    }


def _resolve_subject(case_id: int, seed: str = "", subject_id: int | None = None) -> dict | None:
    if subject_id:
        row = db.query_one("SELECT * FROM subjects WHERE id=? AND case_id=?", (int(subject_id), case_id))
        if row:
            return row
    seed = (seed or "").strip()
    if not seed:
        return None
    row = db.query_one("SELECT * FROM subjects WHERE case_id=? AND name=?", (case_id, seed))
    if row:
        return row
    row = db.query_one(
        """SELECT s.* FROM subject_accounts a JOIN subjects s ON s.id=a.subject_id
           WHERE a.case_id=? AND a.account=?""",
        (case_id, seed),
    )
    if row:
        return row
    return db.query_one(
        "SELECT * FROM subjects WHERE case_id=? AND name LIKE ? ORDER BY id LIMIT 1",
        (case_id, f"%{seed}%"),
    )


def _apply_graph_totals(nodes: dict, edges) -> None:
    """节点进/出 = 当前图内可见边之和（图内口径，与画面一致）。"""
    for node in nodes.values():
        node["in_amount"] = 0.0
        node["in_count"] = 0
        node["out_amount"] = 0.0
        node["out_count"] = 0
    for e in edges.values() if isinstance(edges, dict) else edges:
        src = nodes.get(e["source"])
        dst = nodes.get(e["target"])
        if dst:
            dst["in_amount"] = round(dst["in_amount"] + e["amount"], 2)
            dst["in_count"] += e["count"]
        if src:
            src["out_amount"] = round(src["out_amount"] + e["amount"], 2)
            src["out_count"] += e["count"]


def _merge_by_subject(case_id: int, nodes: dict, edges: dict, smap: dict):
    """把同一涉案主体的多个账户合并成一个节点，边也随之合并（主体内自环计入内部转账）。"""
    merged: dict[str, dict] = {}
    id_map: dict[str, str] = {}
    for nid, node in nodes.items():
        info = smap.get(nid)
        if not info:
            id_map[nid] = nid
            merged[nid] = {**node, "kind": "account"}
            continue
        key = f"S:{info['subject_id']}"
        cur = merged.get(key)
        if cur is None:
            cur = merged[key] = {
                "id": key, "kind": "subject", "subject_id": info["subject_id"],
                "name": info["name"], "account": "", "bank": "",
                "role": info["role"],
                "role_label": ROLE_MAP.get(info["role"], info["role"]),
                "kind_label": KIND_MAP.get(info["kind"], info["kind"]),
                "accounts": [], "level": node["level"],
                "hidden_out": 0, "hidden_in": 0,
                "hidden_out_amount": 0.0, "hidden_in_amount": 0.0,
            }
        cur["accounts"].append({"account": nid, "name": node.get("name") or ""})
        if abs(node["level"]) < abs(cur["level"]):
            cur["level"] = node["level"]
        for k in ("hidden_out", "hidden_in"):
            cur[k] += node.get(k, 0) or 0
        for k in ("hidden_out_amount", "hidden_in_amount"):
            cur[k] += node.get(k, 0.0) or 0.0
        id_map[nid] = key

    merged_edges: dict[tuple, dict] = {}
    internal_count = 0
    internal_amount = 0.0
    for e in edges.values():
        s = id_map.get(e["source"])
        t = id_map.get(e["target"])
        if not s or not t:
            continue
        if s == t:
            internal_count += e["count"]
            internal_amount += e["amount"]
            continue
        cur = merged_edges.get((s, t))
        if cur:
            cur["amount"] = round(cur["amount"] + e["amount"], 2)
            cur["count"] += e["count"]
            cur["first_time"] = min(cur["first_time"], e["first_time"]) if e["first_time"] else cur["first_time"]
            cur["last_time"] = max(cur["last_time"], e["last_time"]) if e["last_time"] else cur["last_time"]
        else:
            merged_edges[(s, t)] = {
                "source": s, "target": t, "amount": round(e["amount"], 2), "count": e["count"],
                "first_time": e.get("first_time"), "last_time": e.get("last_time"),
            }
    _apply_graph_totals(merged, merged_edges)
    return merged, merged_edges, id_map, internal_count, internal_amount


def build_graph(
    case_id: int,
    seed: str = "",
    seed_type: str = "account",
    depth: int = 2,
    direction: str = "both",
    min_amount: float = 0,
    start: str | None = None,
    end: str | None = None,
    min_edge: float = 0,
    source_type: str | None = None,
    channel: str | None = None,
    keyword: str | None = None,
    flag: str | None = None,
    only_subjects: bool = False,
    view: str = "account",
    subject_id: int | None = None,
    max_peers: int = 40,
) -> dict:
    subject = None
    roots: list[dict] = []
    if view == "subject" or subject_id:
        subject = _resolve_subject(case_id, seed, subject_id)
        if not subject:
            return {"nodes": [], "edges": [], "seed": None, "truncated": False, "note": "未找到该涉案主体"}
        account_rows = db.query(
            "SELECT account FROM subject_accounts WHERE subject_id=? AND case_id=? ORDER BY id",
            (subject["id"], case_id),
        )
        accounts = [r["account"] for r in account_rows]
        if not accounts:
            return {"nodes": [], "edges": [], "seed": None, "truncated": False,
                    "note": "该主体尚未关联账户，请先在「涉案主体」中添加账户"}
        roots = [_node(a, subject["name"]) for a in accounts]
        view = "subject"
    else:
        root = resolve_seed(case_id, seed, seed_type)
        if not root:
            return {"nodes": [], "edges": [], "seed": None, "truncated": False, "note": "未找到该对象"}
        roots = [root]

    depth = max(0, min(int(depth), 4))
    max_peers = max(5, min(int(max_peers or 40), 200))
    min_edge = max(0.0, float(min_edge or 0))
    nodes: dict[str, dict] = {}
    visited_level: dict[str, int] = {}
    queue: deque = deque()
    seed_ids: list[str] = []
    for r in roots:
        if r["id"] in nodes:
            continue
        nodes[r["id"]] = {**r, "level": 0, "bank": r.get("bank") or "", "kind": "account"}
        visited_level[r["id"]] = 0
        queue.append(r["id"])
        seed_ids.append(r["id"])
    edges: dict[tuple[str, str], dict] = {}
    trunc_reasons: set[str] = set()
    smap = _subject_map(case_id) if (only_subjects or view == "subject") else {}

    def graph_extra(params: list, peer_col: str | None = None) -> str:
        extra = _time_filter(start, end, params)
        if min_amount:
            extra += " AND amount >= ?"
            params.append(min_amount)
        if source_type:
            extra += " AND source_type = ?"
            params.append(source_type)
        if channel:
            extra += " AND channel LIKE ?"
            params.append(f"%{channel}%")
        if keyword:
            extra += (" AND (COALESCE(summary,'') LIKE ? OR COALESCE(remark,'') LIKE ?"
                      " OR COALESCE(channel,'') LIKE ? OR COALESCE(merchant_name,'') LIKE ?)")
            like = f"%{keyword}%"
            params += [like, like, like, like]
        if flag:
            if flag == "any":
                extra += " AND COALESCE(flag,'')<>''"
            else:
                extra += " AND flag = ?"
                params.append(flag)
        if only_subjects and peer_col:
            extra += f" AND {peer_col} IN (SELECT account FROM subject_accounts WHERE case_id=?)"
            params.append(case_id)
        return extra

    def add_edge(src: str, dst: str, amount: float, count: int, t0: str, t1: str) -> None:
        key = (src, dst)
        if key in edges:
            # 同一条有向边在对端展开时会被再次扫到（如中心←下游的回流边），只累计一次
            return
        if len(edges) >= MAX_EDGES:
            trunc_reasons.add("edges")
            return
        edges[key] = {"source": src, "target": dst, "amount": round(amount, 2),
                      "count": count, "first_time": t0, "last_time": t1}

    def count_groups(current: str, outgoing: bool):
        """统计某节点在未截断时的对手总数/总金额，用于计算被隐藏的部分。"""
        peer_col = "payee_account" if outgoing else "payer_account"
        self_col = "payer_account" if outgoing else "payee_account"
        params2 = [case_id, current]
        extra2 = graph_extra(params2, peer_col)
        having = " HAVING SUM(amount) >= ?" if min_edge else ""
        if min_edge:
            params2.append(min_edge)
        row = db.query_one(
            f"""SELECT COUNT(*) AS cnt, COALESCE(SUM(s),0) AS amt FROM (
                  SELECT {peer_col} AS a, SUM(amount) AS s FROM flows
                  WHERE COALESCE(excluded,0)=0 AND case_id=? AND {self_col}=?{extra2}
                  GROUP BY {peer_col}{having}
                )""",
            tuple(params2),
        )
        return (row["cnt"] or 0, row["amt"] or 0.0) if row else (0, 0.0)

    guard = 0
    while queue and guard < 4000:
        guard += 1
        current = queue.popleft()
        level = visited_level[current]
        if abs(level) >= depth:
            continue
        if len(nodes) >= MAX_NODES:
            trunc_reasons.add("nodes")
            break
        if only_subjects and current not in smap:
            continue

        go_out = direction in ("both", "out") and level >= 0
        go_in = direction in ("both", "in") and level <= 0

        if go_out:
            params: list = [case_id, current]
            extra = graph_extra(params, "payee_account")
            having = " HAVING SUM(amount) >= ?" if min_edge else ""
            if min_edge:
                params.append(min_edge)
            params.append(max_peers + 1)
            rows = db.query(
                f"""SELECT payee_account AS acct, MAX(NULLIF(payee_name,'')) AS nm,
                           MAX(NULLIF(payee_bank,'')) AS bank,
                           SUM(amount) AS s, COUNT(*) AS c,
                           MIN(tx_time) AS t0, MAX(tx_time) AS t1
                    FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payer_account=?{extra}
                    GROUP BY payee_account{having}
                    ORDER BY s DESC LIMIT ?""",
                tuple(params),
            )
            overflow = len(rows) > max_peers
            rows = rows[:max_peers]
            if overflow:
                total_cnt, total_amt = count_groups(current, True)
                shown_amt = sum(r["s"] or 0 for r in rows)
                nodes[current]["hidden_out"] = max(0, total_cnt - len(rows))
                nodes[current]["hidden_out_amount"] = round(max(0.0, total_amt - shown_amt), 2)
                trunc_reasons.add("peers")
            for r in rows:
                if not r["acct"]:
                    continue
                nid = r["acct"]
                if nid not in nodes:
                    if len(nodes) >= MAX_NODES:
                        trunc_reasons.add("nodes")
                        break
                    nodes[nid] = _node(nid, r["nm"] or "", bank=r["bank"] or "",
                                       level=level + 1, first_time=r["t0"], last_time=r["t1"],
                                       kind="account")
                    visited_level[nid] = level + 1
                    queue.append(nid)
                add_edge(current, nid, r["s"] or 0, r["c"], r["t0"], r["t1"])

        if go_in:
            params = [case_id, current]
            extra = graph_extra(params, "payer_account")
            having = " HAVING SUM(amount) >= ?" if min_edge else ""
            if min_edge:
                params.append(min_edge)
            params.append(max_peers + 1)
            rows = db.query(
                f"""SELECT payer_account AS acct, MAX(NULLIF(payer_name,'')) AS nm,
                           MAX(NULLIF(payer_bank,'')) AS bank,
                           SUM(amount) AS s, COUNT(*) AS c,
                           MIN(tx_time) AS t0, MAX(tx_time) AS t1
                    FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payee_account=?{extra}
                    GROUP BY payer_account{having}
                    ORDER BY s DESC LIMIT ?""",
                tuple(params),
            )
            overflow = len(rows) > max_peers
            rows = rows[:max_peers]
            if overflow:
                total_cnt, total_amt = count_groups(current, False)
                shown_amt = sum(r["s"] or 0 for r in rows)
                nodes[current]["hidden_in"] = max(0, total_cnt - len(rows))
                nodes[current]["hidden_in_amount"] = round(max(0.0, total_amt - shown_amt), 2)
                trunc_reasons.add("peers")
            for r in rows:
                if not r["acct"]:
                    continue
                nid = r["acct"]
                if nid not in nodes:
                    if len(nodes) >= MAX_NODES:
                        trunc_reasons.add("nodes")
                        break
                    nodes[nid] = _node(nid, r["nm"] or "", bank=r["bank"] or "",
                                       level=level - 1, first_time=r["t0"], last_time=r["t1"],
                                       kind="account")
                    visited_level[nid] = level - 1
                    queue.append(nid)
                add_edge(nid, current, r["s"] or 0, r["c"], r["t0"], r["t1"])

    _apply_graph_totals(nodes, edges)

    internal_count = 0
    internal_amount = 0.0
    id_map = {nid: nid for nid in nodes}
    if view == "subject":
        nodes, edges, id_map, internal_count, internal_amount = _merge_by_subject(
            case_id, nodes, edges, _subject_map(case_id))

    seed_node = nodes.get(id_map.get(seed_ids[0])) if seed_ids else None
    node_list = sorted(nodes.values(), key=lambda n: (n["level"], -(n.get("out_amount") or 0)))
    edge_list = sorted(edges.values(), key=lambda e: -e["amount"])
    total_amount = round(sum(e["amount"] for e in edge_list), 2)
    hidden_peer_count = sum((n.get("hidden_out") or 0) + (n.get("hidden_in") or 0) for n in node_list)
    hidden_peer_amount = round(sum(
        (n.get("hidden_out_amount") or 0) + (n.get("hidden_in_amount") or 0) for n in node_list), 2)
    return {
        "seed": seed_node,
        "nodes": node_list,
        "edges": edge_list,
        "truncated": bool(trunc_reasons),
        "truncated_reasons": sorted(trunc_reasons),
        "depth": depth,
        "direction": direction,
        "view": view,
        "subject": ({"id": subject["id"], "name": subject["name"], "role": subject["role"]}
                    if subject else None),
        "stats": {
            "node_count": len(node_list),
            "edge_count": len(edge_list),
            "total_amount": total_amount,
            "hidden_peer_count": hidden_peer_count,
            "hidden_peer_amount": hidden_peer_amount,
            "internal_transfer_count": internal_count,
            "internal_transfer_amount": round(internal_amount, 2),
            "max_peers": max_peers,
            "min_edge": min_edge,
        },
        "filters": {
            "min_amount": min_amount, "min_edge": min_edge, "source_type": source_type or "",
            "channel": channel or "", "keyword": keyword or "", "flag": flag or "",
            "only_subjects": bool(only_subjects), "start": start or "", "end": end or "",
        },
    }


# ------------------------------------------------------------------ 时间递推 / 逆推
def trace(
    case_id: int,
    seed: str,
    mode: str = "forward",
    depth: int = 3,
    window_hours: int = 72,
    min_amount: float = 0,
    max_nodes_per_level: int = 25,
) -> dict:
    root = resolve_seed(case_id, seed, "account")
    if not root:
        return {"layers": [], "edges": [], "seed": None, "note": "未找到该对象"}

    depth = max(1, min(int(depth), 5))
    forward = mode != "backward"
    nodes: dict[str, dict] = {
        root["id"]: {**root, "level": 0, "arrive_time": None, "arrive_amount": 0.0, "paths": 1}
    }
    edges: list[dict] = []
    frontier = [root["id"]]
    seen_edges: set[tuple[str, str, str]] = set()

    for level in range(1, depth + 1):
        if not frontier:
            break
        marks = ",".join("?" * len(frontier))
        params: list = [case_id]
        if forward:
            sql = f"""SELECT payer_account AS src, payee_account AS dst,
                             MAX(NULLIF(payee_name,'')) AS dst_name,
                             MAX(NULLIF(payer_name,'')) AS src_name,
                             SUM(amount) AS s, COUNT(*) AS c,
                             MIN(tx_time) AS t0, MAX(tx_time) AS t1
                      FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payer_account IN ({marks}) AND payee_account<>''
                        AND amount >= ?
                      GROUP BY payer_account, payee_account"""
            params += frontier + [min_amount]
        else:
            sql = f"""SELECT payee_account AS src, payer_account AS dst,
                             MAX(NULLIF(payer_name,'')) AS dst_name,
                             MAX(NULLIF(payee_name,'')) AS src_name,
                             SUM(amount) AS s, COUNT(*) AS c,
                             MIN(tx_time) AS t0, MAX(tx_time) AS t1
                      FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payee_account IN ({marks}) AND payer_account<>''
                        AND amount >= ?
                      GROUP BY payee_account, payer_account"""
            params += frontier + [min_amount]

        rows = db.query(sql, tuple(params))

        # 按来源聚合，只保留金额最大的若干去向，避免爆炸
        per_src: dict[str, list] = defaultdict(list)
        for r in rows:
            per_src[r["src"]].append(r)

        candidates: dict[str, dict] = {}
        new_edges: list[dict] = []
        for src, items in per_src.items():
            src_node = nodes.get(src)
            if not src_node:
                continue
            items.sort(key=lambda r: -(r["s"] or 0))
            for r in items[:max_nodes_per_level]:
                dst = r["dst"]
                if not dst or dst == src:
                    continue
                if dst in nodes and nodes[dst]["level"] < level:
                    continue  # 不回指上层，保证 DAG
                t0, t1 = r["t0"], r["t1"]
                # 时间约束：正向必须晚于上游到账，反向必须早于上游支出
                anchor = src_node.get("arrive_time")
                if anchor:
                    if forward:
                        if not t0 or t0 < anchor:
                            continue
                        if (hours_between(anchor, t0) or 0) > window_hours:
                            continue
                    else:
                        if not t1 or t1 > anchor:
                            continue
                        if (hours_between(t1, anchor) or 0) > window_hours:
                            continue

                key = (src, dst, t0 or "")
                if key in seen_edges:
                    continue
                seen_edges.add(key)
                cand = candidates.get(dst)
                if cand is None:
                    nodes[dst] = nodes.get(dst) or {
                        "id": dst, "account": dst, "name": r["dst_name"] or "",
                        "level": level, "arrive_time": t0 if forward else t1,
                        "arrive_amount": 0.0, "paths": 0,
                    }
                    candidates[dst] = nodes[dst]
                node = candidates[dst]
                node["arrive_amount"] = round(node["arrive_amount"] + (r["s"] or 0), 2)
                node["paths"] += 1
                if forward:
                    if not node.get("arrive_time") or (t0 and t0 < node["arrive_time"]):
                        node["arrive_time"] = t0
                else:
                    if not node.get("arrive_time") or (t1 and t1 > node["arrive_time"]):
                        node["arrive_time"] = t1
                new_edges.append({
                    "source": src, "target": dst, "amount": round(r["s"] or 0, 2),
                    "count": r["c"], "first_time": t0, "last_time": t1, "level": level,
                })

        new_edges.sort(key=lambda e: -e["amount"])
        edges.extend(new_edges[: max_nodes_per_level * 4])
        frontier = [nid for nid, n in candidates.items() if n["level"] == level]

    layer_map: dict[int, list] = defaultdict(list)
    for node in nodes.values():
        layer_map[node["level"]].append(node)
    layers = [
        {"level": lv, "nodes": sorted(items, key=lambda n: -(n.get("arrive_amount") or 0))}
        for lv, items in sorted(layer_map.items())
    ]

    seed_out = db.query_one(
        "SELECT COALESCE(SUM(amount),0) s FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payer_account=?",
        (case_id, root["account"]),
    ) if root["account"] else None

    return {
        "seed": root,
        "mode": mode,
        "layers": layers,
        "edges": edges,
        "stats": {
            "node_count": len(nodes),
            "edge_count": len(edges),
            "total_out": round(seed_out["s"], 2) if seed_out else 0,
            "max_level": max(layer_map) if layer_map else 0,
        },
    }


# ------------------------------------------------------------------ 资金回流
def backflow(
    case_id: int,
    seed: str,
    depth: int = 6,
    window_days: int = 30,
    min_amount: float = 0,
    max_paths: int = 30,
) -> dict:
    """检测 起点 → … → 起点 的资金环路（时间必须递增）。"""
    root = resolve_seed(case_id, seed, "account")
    if not root or not root["account"]:
        return {"paths": [], "seed": None, "stats": {"path_count": 0, "back_amount": 0}}

    depth = max(2, min(int(depth), 8))
    window_hours = max(1, window_days) * 24
    start_acct = root["account"]

    # 邻接表：保留逐笔时间，才能判断「钱回来之后又出去」
    rows = db.query(
        """SELECT payer_account AS src, payee_account AS dst, tx_time, amount,
                  payer_name, payee_name
           FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payer_account<>'' AND payee_account<>'' AND amount >= ?
           ORDER BY tx_time LIMIT 300000""",
        (case_id, min_amount),
    )
    adj: dict[str, dict[str, dict]] = defaultdict(dict)
    names: dict[str, str] = {start_acct: root["name"]}
    for r in rows:
        src, dst = r["src"], r["dst"]
        if src == dst:
            continue
        item = adj[src].get(dst)
        if item is None:
            item = {"dst": dst, "times": [], "amounts": [], "total": 0.0}
            adj[src][dst] = item
        if r["tx_time"]:
            item["times"].append(r["tx_time"])
            item["amounts"].append(r["amount"] or 0)
        item["total"] += r["amount"] or 0
        names.setdefault(src, r["payer_name"] or src)
        names.setdefault(dst, r["payee_name"] or dst)

    # 每个节点按总金额取前 80 个对手，控制搜索空间
    adjacency: dict[str, list] = {}
    for src, targets in adj.items():
        items = sorted(targets.values(), key=lambda x: -x["total"])[:80]
        adjacency[src] = items

    paths: list[dict] = []
    state = {"paths": 0, "steps": 0}
    max_steps = 300_000

    def next_step(edge: dict, t_cursor: str | None):
        """在时间有序的流水里找到第一条晚于游标的记录。"""
        times = edge["times"]
        if not times:
            return None
        idx = bisect.bisect_left(times, t_cursor) if t_cursor else 0
        if idx >= len(times):
            return None
        return times[idx], edge["amounts"][idx]

    def dfs(current: str, path: list[dict], visited: set[str], t_cursor: str | None, budget_left: int):
        if state["paths"] >= max_paths or budget_left <= 0 or state["steps"] > max_steps:
            return
        for edge in adjacency.get(current, []):
            state["steps"] += 1
            if state["steps"] > max_steps or state["paths"] >= max_paths:
                return
            nxt = edge["dst"]
            found = next_step(edge, t_cursor)
            if not found:
                continue
            t, amt = found
            if t_cursor and hours_between(t_cursor, t) > window_hours:
                continue
            step = {"from": current, "to": nxt, "amount": round(amt, 2), "time": t}
            if nxt == start_acct:
                full = path + [step]
                amount = min(s["amount"] for s in full)
                paths.append({
                    "nodes": [start_acct] + [s["to"] for s in full],
                    "steps": full,
                    "amount": round(amount, 2),
                    "depth": len(full),
                    "start_time": full[0]["time"],
                    "end_time": full[-1]["time"],
                })
                state["paths"] += 1
                continue
            if nxt in visited or nxt not in adjacency:
                continue
            visited.add(nxt)
            dfs(nxt, path + [step], visited, t, budget_left - 1)
            visited.discard(nxt)

    dfs(start_acct, [], {start_acct}, None, depth)

    out_total = db.query_one(
        "SELECT COALESCE(SUM(amount),0) s, COUNT(*) c FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payer_account=?",
        (case_id, start_acct),
    )
    # 回流金额按「回到起点的最后一笔」去重统计，避免同一笔回流被多条上游路径重复计入
    seen_returns: set[tuple] = set()
    back_total = 0.0
    for p in paths:
        last = p["steps"][-1]
        key = (last["from"], last["to"], last["time"], last["amount"])
        if key in seen_returns:
            continue
        seen_returns.add(key)
        back_total += last["amount"]

    out_amount = round(out_total["s"], 2) if out_total else 0
    ratio = round(min(100.0, safe_div(back_total, out_amount) * 100), 2) if out_amount else 0.0
    paths.sort(key=lambda p: -p["amount"])
    serialized = []
    for i, p in enumerate(paths, 1):
        p["id"] = i
        p["path_label"] = " → ".join(names.get(n, n) for n in p["nodes"])
        p["node_names"] = [names.get(n, n) for n in p["nodes"]]
        serialized.append(p)

    return {
        "seed": root,
        "paths": serialized,
        "stats": {
            "path_count": len(serialized),
            "back_amount": round(back_total, 2),
            "out_amount": out_amount,
            "out_count": out_total["c"] if out_total else 0,
            "back_ratio": ratio,
            "depth": depth,
            "window_days": window_days,
        },
    }


# ------------------------------------------------------------------ 过桥中转
def bridge(
    case_id: int,
    min_in: float = 50000,
    max_keep_ratio: float = 0.15,
    window_hours: int = 48,
    limit: int = 50,
) -> dict:
    """过桥：大额进、几乎等额出、留存极低且周转快。"""
    rows = db.query(
        """SELECT account, MAX(name) AS name,
                  SUM(in_amount) AS in_amt, SUM(in_count) AS in_cnt,
                  SUM(out_amount) AS out_amt, SUM(out_count) AS out_cnt,
                  MIN(in_time) AS first_in, MAX(out_time) AS last_out
           FROM (
             SELECT payee_account AS account, MAX(NULLIF(payee_name,'')) AS name,
                    SUM(amount) AS in_amount, COUNT(*) AS in_count, 0 AS out_amount,
                    0 AS out_count, MIN(tx_time) AS in_time, NULL AS out_time
               FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payee_account<>'' GROUP BY payee_account
             UNION ALL
             SELECT payer_account, MAX(NULLIF(payer_name,'')), 0, 0,
                    SUM(amount), COUNT(*), NULL, MAX(tx_time)
               FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payer_account<>'' GROUP BY payer_account
           )
           GROUP BY account
           HAVING SUM(in_amount) >= ? AND SUM(in_count) >= 2 AND SUM(out_amount) > 0""",
        (case_id, case_id, min_in),
    )

    candidates = []
    for r in rows:
        in_amt = r["in_amt"] or 0
        out_amt = r["out_amt"] or 0
        keep = (in_amt - out_amt) / in_amt if in_amt else 0
        # 过桥特征：留存在 0 附近（允许小幅透支），但不应大量净流出
        if keep > max_keep_ratio or keep < -0.02:
            continue
        throughput = min(in_amt, out_amt) / max(in_amt, out_amt) if max(in_amt, out_amt) else 0
        if throughput < 0.75:
            continue
        candidates.append({
            "account": r["account"],
            "name": r["name"] or "",
            "in_amount": in_amt,
            "out_amount": out_amt,
            "in_count": r["in_cnt"],
            "out_count": r["out_cnt"],
            "keep": keep,
            "throughput": throughput,
        })

    candidates.sort(key=lambda x: -x["in_amount"])
    items = []
    for c in candidates[:40]:
        hold, matched = _holding_hours(case_id, c["account"])
        speed = 1.0
        if hold is not None:
            speed = 1.0 if hold <= window_hours else max(0.2, window_hours / hold)
        score = round((1 - c["keep"]) * c["throughput"] * speed * 100, 1)
        items.append({
            "account": c["account"],
            "name": c["name"],
            "in_amount": round(c["in_amount"], 2),
            "out_amount": round(c["out_amount"], 2),
            "in_count": c["in_count"],
            "out_count": c["out_count"],
            "keep_amount": round(c["in_amount"] - c["out_amount"], 2),
            "keep_ratio": round(c["keep"] * 100, 2),
            "throughput": round(c["throughput"] * 100, 2),
            "hours": hold,
            "matched_rate": round(safe_div(matched, c["in_amount"]) * 100, 2),
            "score": score,
            "level": "high" if score >= 70 else ("mid" if score >= 45 else "low"),
        })

    items.sort(key=lambda x: (-x["score"], -x["in_amount"]))
    return {"items": items[:limit], "total": len(items)}


def _holding_hours(case_id: int, account: str) -> tuple[float | None, float]:
    """按 FIFO 配对进出账，计算资金加权停留时长（小时）与已配对金额。"""
    rows = db.query(
        """SELECT tx_time, amount, dir FROM (
             SELECT tx_time, amount, 'in' AS dir, id
               FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payee_account = ?
             UNION ALL
             SELECT tx_time, amount, 'out' AS dir, id
               FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payer_account = ?
           ) ORDER BY tx_time, id""",
        (case_id, account, case_id, account),
    )
    pending: deque = deque()
    weighted: list[tuple[float, float]] = []
    matched = 0.0
    for r in rows:
        amount = r["amount"] or 0
        if amount <= 0:
            continue
        if r["dir"] == "in":
            pending.append([r["tx_time"], amount])
            continue
        need = amount
        while need > 1e-6 and pending:
            t_in, avail = pending[0]
            used = min(avail, need)
            weighted.append((used, hours_between(t_in, r["tx_time"])))
            matched += used
            need -= used
            if used >= avail - 1e-6:
                pending.popleft()
            else:
                pending[0][1] = avail - used
    if not weighted:
        return None, 0.0
    total = sum(w for w, _ in weighted)
    weighted.sort(key=lambda x: x[1])
    acc = 0.0
    for w, h in weighted:
        acc += w
        if acc >= total / 2:
            return round(h, 2), round(matched, 2)
    return round(weighted[-1][1], 2), round(matched, 2)


# ------------------------------------------------------------------ 高频高额
def frequency(case_id: int, metric: str = "count", limit: int = 50) -> dict:
    rows = db.query(
        """SELECT account, MAX(name) AS name,
                  SUM(amount) AS total, SUM(cnt) AS cnt, MAX(mx) AS max_amount,
                  COUNT(*) AS days, MIN(t0) AS first_time, MAX(t1) AS last_time
           FROM (
             SELECT payer_account AS account, MAX(NULLIF(payer_name,'')) AS name,
                    SUM(amount) AS amount, COUNT(*) AS cnt, MAX(amount) AS mx,
                    COUNT(DISTINCT substr(tx_time,1,10)) AS days,
                    MIN(tx_time) AS t0, MAX(tx_time) AS t1
               FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payer_account<>'' GROUP BY payer_account
             UNION ALL
             SELECT payee_account, MAX(NULLIF(payee_name,'')), SUM(amount), COUNT(*),
                    MAX(amount), COUNT(DISTINCT substr(tx_time,1,10)), MIN(tx_time), MAX(tx_time)
               FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payee_account<>'' GROUP BY payee_account
           )
           GROUP BY account""",
        (case_id, case_id),
    )
    items = []
    for r in rows:
        items.append({
            "account": r["account"],
            "name": r["name"] or "",
            "total": round(r["total"] or 0, 2),
            "count": r["cnt"],
            "max_amount": round(r["max_amount"] or 0, 2),
            "avg_amount": round((r["total"] or 0) / r["cnt"], 2) if r["cnt"] else 0,
            "days": r["days"],
            "first_time": r["first_time"],
            "last_time": r["last_time"],
        })

    if not items:
        return {"items": [], "thresholds": {}}

    counts = sorted(x["count"] for x in items)
    totals = sorted(x["total"] for x in items)

    def pct(sorted_values, q):
        if not sorted_values:
            return 0
        idx = min(len(sorted_values) - 1, int(len(sorted_values) * q))
        return sorted_values[idx]

    thr_count = pct(counts, 0.95)
    thr_amount = pct(totals, 0.95)

    for x in items:
        x["high_count"] = x["count"] >= thr_count and x["count"] > 0
        x["high_amount"] = x["total"] >= thr_amount and x["total"] > 0
        tags = []
        if x["high_count"]:
            tags.append("高频")
        if x["high_amount"]:
            tags.append("高额")
        x["tags"] = tags

    items.sort(key=(lambda x: (-x["count"], -x["total"])) if metric == "count" else (lambda x: -x["total"]))
    return {
        "items": items[:limit],
        "total": len(items),
        "thresholds": {
            "count": thr_count,
            "amount": round(thr_amount, 2),
            "account_count": len(items),
        },
    }


# ------------------------------------------------------------------ 打散 / 归集
def split_aggregate(
    case_id: int,
    mode: str = "split",
    window_days: int = 7,
    min_fanout: int = 5,
    min_amount: float = 1000,
    limit: int = 30,
) -> dict:
    """打散：一人 → 多账户；归集：多账户 → 一人。同一时间窗口内金额接近。"""
    split_mode = mode != "aggregate"
    src_col, dst_col = ("payer_account", "payee_account") if split_mode else ("payee_account", "payer_account")
    src_name, dst_name = ("payer_name", "payee_name") if split_mode else ("payee_name", "payer_name")

    # 先用 SQL 找出「对手数达标」的候选账户，再只取这些账户的流水，避免全量载入
    candidates = db.query(
        f"""SELECT {src_col} AS hub FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND {src_col}<>'' AND {dst_col}<>'' AND amount >= ?
            GROUP BY hub
            HAVING COUNT(DISTINCT {dst_col}) >= ?
            ORDER BY COUNT(*) DESC
            LIMIT 200""",
        (case_id, min_amount, min_fanout),
    )
    hub_list = [r["hub"] for r in candidates]
    if not hub_list:
        return {"mode": "split" if split_mode else "aggregate", "items": [], "total": 0,
                "window_days": window_days, "min_fanout": min_fanout}

    marks = ",".join("?" * len(hub_list))
    rows = db.query(
        f"""SELECT {src_col} AS hub, {dst_col} AS peer, tx_time, amount
            FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND {src_col} IN ({marks}) AND {dst_col}<>'' AND amount >= ?
            ORDER BY {src_col}, tx_time""",
        tuple([case_id] + hub_list + [min_amount]),
    )

    buckets: dict[str, list] = defaultdict(list)
    for r in rows:
        buckets[r["hub"]].append((_epoch(r["tx_time"]), r["tx_time"], r["peer"], r["amount"] or 0))

    # 补充名称
    names: dict[str, str] = {}
    for r in db.query(
        f"SELECT {src_col} a, MAX(NULLIF({src_name},'')) nm FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? GROUP BY a",
        (case_id,),
    ):
        names[r["a"]] = r["nm"] or ""

    window_secs = max(1, window_days) * 86400
    results = []
    for hub, edges in buckets.items():
        if len(edges) < min_fanout:
            continue
        best = None
        counts: dict[str, int] = {}
        min_q: deque = deque()
        max_q: deque = deque()
        left = 0
        running = 0.0
        for right, (t, t_text, peer, amount) in enumerate(edges):
            counts[peer] = counts.get(peer, 0) + 1
            running += amount
            # 单调队列维护窗口内金额的最小/最大值
            while min_q and edges[min_q[-1]][3] >= amount:
                min_q.pop()
            min_q.append(right)
            while max_q and edges[max_q[-1]][3] <= amount:
                max_q.pop()
            max_q.append(right)

            while t - edges[left][0] > window_secs:
                drop = edges[left]
                counts[drop[2]] -= 1
                if counts[drop[2]] == 0:
                    del counts[drop[2]]
                running -= drop[3]
                left += 1
                while min_q and min_q[0] < left:
                    min_q.popleft()
                while max_q and max_q[0] < left:
                    max_q.popleft()

            if len(counts) < min_fanout or not min_q or not max_q:
                continue
            count = right - left + 1
            if count < 2:
                continue
            lo = edges[min_q[0]][3]
            hi = edges[max_q[0]][3]
            if lo <= 0 or hi / lo > 3:      # 金额需相对接近，排除大小单混合
                continue
            total = running
            score = len(counts) * (1 + min(1.0, total / 1_000_000))
            if best is None or score > best["score"]:
                window = edges[left:right + 1]
                peer_totals: dict[str, list] = {}
                for _t, _text, p, a in window:
                    item = peer_totals.setdefault(p, [0.0, 0])
                    item[0] += a
                    item[1] += 1
                best = {
                    "hub": hub,
                    "name": names.get(hub, ""),
                    "peer_count": len(counts),
                    "count": count,
                    "total": round(total, 2),
                    "avg": round(total / count, 2),
                    "start": window[0][1],
                    "end": window[-1][1],
                    "score": round(score, 2),
                    "peers": [
                        {"peer": p, "amount": round(v[0], 2), "count": v[1]}
                        for p, v in sorted(peer_totals.items(), key=lambda kv: -kv[1][0])[:20]
                    ],
                }
        if best:
            results.append(best)

    results.sort(key=lambda x: (-x["peer_count"], -x["total"]))
    return {
        "mode": "split" if split_mode else "aggregate",
        "items": results[:limit],
        "total": len(results),
        "window_days": window_days,
        "min_fanout": min_fanout,
    }


# ------------------------------------------------------------------ 现金对敲
def cash_match(
    case_id: int,
    window_hours: int = 72,
    tolerance: float = 0.05,
    min_amount: float = 5000,
    limit: int = 50,
) -> dict:
    """同一对账户之间、方向相反、金额接近、时间相近的两笔流水。"""
    rows = db.query(
        """SELECT id, payer_account AS a, payee_account AS b, payer_name AS an,
                  payee_name AS bn, amount, tx_time
           FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payer_account<>'' AND payee_account<>''
             AND amount >= ? ORDER BY tx_time LIMIT 200000""",
        (case_id, min_amount),
    )

    pairs: dict[tuple[str, str], list] = defaultdict(list)
    for r in rows:
        key = tuple(sorted((r["a"], r["b"])))
        pairs[key].append(dict(r))

    matches = []
    for key, items in pairs.items():
        if len(items) < 2:
            continue
        items.sort(key=lambda x: x["tx_time"])
        used: set[int] = set()
        for i, first in enumerate(items):
            if i in used:
                continue
            for j in range(i + 1, len(items)):
                if j in used:
                    continue
                second = items[j]
                if second["tx_time"] > first["tx_time"] and (
                    hours_between(first["tx_time"], second["tx_time"]) > window_hours
                ):
                    break
                if not ((second["a"] == first["b"]) and (second["b"] == first["a"])):
                    continue
                if first["a"] == second["a"]:
                    continue
                diff = abs(first["amount"] - second["amount"])
                base = max(first["amount"], second["amount"]) or 1
                if diff / base > tolerance:
                    continue
                used.add(i)
                used.add(j)
                matches.append({
                    "account_a": first["a"],
                    "name_a": first["an"] or "",
                    "account_b": first["b"],
                    "name_b": first["bn"] or "",
                    "out_id": first["id"],
                    "in_id": second["id"],
                    "out_amount": round(first["amount"], 2),
                    "in_amount": round(second["amount"], 2),
                    "diff": round(diff, 2),
                    "diff_ratio": round(diff / base * 100, 2),
                    "out_time": first["tx_time"],
                    "in_time": second["tx_time"],
                    "hours": hours_between(first["tx_time"], second["tx_time"]),
                })
                break

    matches.sort(key=lambda x: -x["out_amount"])
    return {
        "items": matches[:limit],
        "total": len(matches),
        "window_hours": window_hours,
        "tolerance": tolerance,
    }


# ------------------------------------------------------------------ 账户画像
def account_profile(case_id: int, account: str, limit: int = 10) -> dict:
    account = (account or "").strip()
    if not account:
        return {}
    info = db.query_one(
        """SELECT MAX(NULLIF(payer_name,'')) AS nm, MIN(tx_time) AS t0, MAX(tx_time) AS t1,
                  COUNT(*) AS c, COALESCE(SUM(amount),0) AS s
           FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payer_account=?""",
        (case_id, account),
    )
    out_agg = db.query_one(
        "SELECT COALESCE(SUM(amount),0) s, COUNT(*) c FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payer_account=?",
        (case_id, account),
    )
    in_agg = db.query_one(
        "SELECT COALESCE(SUM(amount),0) s, COUNT(*) c FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payee_account=?",
        (case_id, account),
    )
    payers = db.query(
        """SELECT payer_account a, MAX(NULLIF(payer_name,'')) nm, SUM(amount) s, COUNT(*) c
           FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payee_account=? GROUP BY payer_account
           ORDER BY s DESC LIMIT ?""",
        (case_id, account, limit),
    )
    payees = db.query(
        """SELECT payee_account a, MAX(NULLIF(payee_name,'')) nm, SUM(amount) s, COUNT(*) c
           FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payer_account=? GROUP BY payee_account
           ORDER BY s DESC LIMIT ?""",
        (case_id, account, limit),
    )
    monthly = db.query(
        """SELECT substr(tx_time,1,7) m,
                  SUM(CASE WHEN payee_account=? THEN amount ELSE 0 END) AS in_amt,
                  SUM(CASE WHEN payer_account=? THEN amount ELSE 0 END) AS out_amt
           FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND (payer_account=? OR payee_account=?)
           GROUP BY m ORDER BY m""",
        (account, account, case_id, account, account),
    )
    return {
        "account": account,
        "name": (info["nm"] if info else "") or "",
        "first_time": info["t0"] if info else None,
        "last_time": info["t1"] if info else None,
        "in_amount": round(in_agg["s"], 2) if in_agg else 0,
        "in_count": in_agg["c"] if in_agg else 0,
        "out_amount": round(out_agg["s"], 2) if out_agg else 0,
        "out_count": out_agg["c"] if out_agg else 0,
        "net_amount": round((in_agg["s"] if in_agg else 0) - (out_agg["s"] if out_agg else 0), 2),
        "top_payers": [{"account": r["a"], "name": r["nm"] or "", "amount": round(r["s"], 2), "count": r["c"]} for r in payers],
        "top_payees": [{"account": r["a"], "name": r["nm"] or "", "amount": round(r["s"], 2), "count": r["c"]} for r in payees],
        "monthly": [{"month": r["m"], "in": round(r["in_amt"], 2), "out": round(r["out_amt"], 2)} for r in monthly],
    }


def account_ranking(case_id: int, sort: str = "amount", limit: int = 50) -> dict:
    rows = db.query(
        """SELECT account, MAX(name) AS name,
                  SUM(in_amount) AS in_amount, SUM(out_amount) AS out_amount,
                  SUM(cnt) AS cnt, SUM(net) AS net
           FROM (
             SELECT payee_account AS account, MAX(NULLIF(payee_name,'')) AS name,
                    SUM(amount) AS in_amount, 0 AS out_amount, COUNT(*) AS cnt, SUM(amount) AS net
               FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payee_account<>'' GROUP BY payee_account
             UNION ALL
             SELECT payer_account, MAX(NULLIF(payer_name,'')), 0, SUM(amount), COUNT(*), -SUM(amount)
               FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payer_account<>'' GROUP BY payer_account
           ) GROUP BY account""",
        (case_id, case_id),
    )
    items = []
    for r in rows:
        in_amt = r["in_amount"] or 0
        out_amt = r["out_amount"] or 0
        items.append({
            "account": r["account"],
            "name": r["name"] or "",
            "in_amount": round(in_amt, 2),
            "out_amount": round(out_amt, 2),
            "total_amount": round(in_amt + out_amt, 2),
            "count": r["cnt"],
            "net": round(in_amt - out_amt, 2),
        })
    if sort == "count":
        items.sort(key=lambda x: -x["count"])
    elif sort == "net":
        items.sort(key=lambda x: -x["net"])
    elif sort == "in":
        items.sort(key=lambda x: -x["in_amount"])
    elif sort == "out":
        items.sort(key=lambda x: -x["out_amount"])
    else:
        items.sort(key=lambda x: -x["total_amount"])
    return {"items": items[:limit], "total": len(items)}


# ------------------------------------------------------------------ 佣金抽成
def commission(
    case_id: int,
    window_hours: float = 24,
    min_samples: int = 3,
    ratio_tolerance: float = 0.1,
    min_inflow: float = 1000,
    limit: int = 50,
) -> dict:
    """检测「佣金卡 / 抽成卡」：账户收到资金后，在时间窗内按稳定比例转出，抽留固定比例。

    逻辑（对每个账户）：
      1. 取入账金额 >= min_inflow 的入账事件；
      2. 对每笔入账，统计其后 window_hours 内该账户转出的合计；
      3. 转出/入账 = 比例 r（0<r<1）；若至少 min_samples 个样本、且比例波动 <= ratio_tolerance，
         视为「每笔即转、稳定抽成」的佣金卡。
    """
    window_secs = max(0.5, float(window_hours)) * 3600
    tol = max(0.0, float(ratio_tolerance))
    candidates = db.query(
        """SELECT payee_account AS acct, MAX(NULLIF(payee_name,'')) AS nm, COUNT(*) AS c, SUM(amount) AS s
           FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND amount>=? AND payee_account<>''
           GROUP BY payee_account HAVING COUNT(*) >= ? ORDER BY s DESC LIMIT 400""",
        (case_id, min_inflow, min_samples),
    )
    items = []
    for cand in candidates:
        acct = cand["acct"]
        ins = db.query(
            "SELECT tx_time, amount FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? "
            "AND payee_account=? AND amount>=? ORDER BY tx_time",
            (case_id, acct, min_inflow),
        )
        outs = db.query(
            "SELECT tx_time, amount FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? "
            "AND payer_account=? ORDER BY tx_time",
            (case_id, acct),
        )
        out_epochs = [_epoch(r["tx_time"]) for r in outs]
        out_amounts = [r["amount"] or 0 for r in outs]
        prefix = [0.0]
        for a in out_amounts:
            prefix.append(prefix[-1] + a)

        samples = []
        for r in ins:
            t0 = _epoch(r["tx_time"])
            lo = bisect.bisect_left(out_epochs, t0)
            hi = bisect.bisect_right(out_epochs, t0 + window_secs)
            s_out = prefix[hi] - prefix[lo]
            amt = r["amount"] or 0
            if s_out > 0 and amt > 0:
                ratio = s_out / amt
                if 0 < ratio < 1:
                    samples.append((r["tx_time"], round(amt, 2), round(s_out, 2), round(ratio, 4)))
        if len(samples) < min_samples:
            continue
        ratios = [s[3] for s in samples]
        if max(ratios) - min(ratios) > tol:
            continue
        avg_ratio = sum(ratios) / len(ratios)
        if avg_ratio >= 0.99:          # 几乎全额转出 → 更接近过桥，而非抽成
            continue
        total_in = round(sum(s[1] for s in samples), 2)
        total_out = round(sum(s[2] for s in samples), 2)
        items.append({
            "account": acct,
            "name": cand["nm"] or "",
            "samples": len(samples),
            "avg_ratio": round(avg_ratio, 4),
            "commission_rate": round((1 - avg_ratio) * 100, 2),
            "total_in": total_in,
            "total_out": total_out,
            "retained": round(total_in - total_out, 2),
            "window_hours": window_hours,
            "detail": [
                {"time": s[0][:19], "in": s[1], "out": s[2], "ratio": round(s[3] * 100, 1)}
                for s in samples[:20]
            ],
        })
    items.sort(key=lambda x: (-x["samples"], -x["total_in"]))
    return {
        "items": items[:limit],
        "total": len(items),
        "window_hours": window_hours,
        "min_samples": min_samples,
        "ratio_tolerance": ratio_tolerance,
        "min_inflow": min_inflow,
    }


# ------------------------------------------------------------------ 海外消费
def _foreign_hits(*texts) -> tuple[list[str], bool]:
    text = " ".join((t or "") for t in texts).lower()
    countries = [label for label, kws in FOREIGN_COUNTRIES if any(k in text for k in kws)]
    generic = any(k in text for k in FOREIGN_GENERIC)
    return countries, generic


def foreign_consumption(
    case_id: int,
    min_foreign_count: int = 2,
    min_foreign_countries: int = 1,
    min_foreign_ratio: float = 5.0,
    start: str | None = None,
    end: str | None = None,
    limit: int = 50,
) -> dict:
    """检测「海外消费异常卡」：账户转出中出现境外/跨境/外币交易，按笔数、涉及国家数、占比筛选。"""
    params: list = [case_id]
    extra = _time_filter(start, end, params)
    rows = db.query(
        f"""SELECT payer_account AS acct, amount, tx_time,
                   summary, channel, merchant_name, remark, payment_type
            FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND payer_account<>''{extra}
            ORDER BY tx_time""",
        tuple(params),
    )
    names: dict[str, str] = {}
    for r in db.query(
        "SELECT payer_account AS a, MAX(NULLIF(payer_name,'')) AS nm FROM flows "
        "WHERE COALESCE(excluded,0)=0 AND case_id=? AND payer_account<>'' GROUP BY payer_account",
        (case_id,),
    ):
        if r["a"]:
            names[r["a"]] = r["nm"] or ""
    agg: dict[str, dict] = {}
    for r in rows:
        acct = r["acct"]
        if not acct:
            continue
        countries, generic = _foreign_hits(r["summary"], r["channel"], r["merchant_name"], r["remark"], r["payment_type"])
        if not countries and not generic:
            continue
        a = agg.setdefault(acct, {
            "account": acct, "name": names.get(acct, ""), "foreign_count": 0, "foreign_amount": 0.0,
            "countries": set(), "generic_count": 0, "samples": [], "total_out_count": 0, "total_out_amount": 0.0,
        })
        a["foreign_count"] += 1
        a["foreign_amount"] += r["amount"] or 0
        a["countries"].update(countries)
        if not countries:
            a["generic_count"] += 1
        if len(a["samples"]) < 10:
            a["samples"].append({
                "time": (r["tx_time"] or "")[:19], "amount": round(r["amount"] or 0, 2),
                "countries": countries, "generic": generic and not countries,
                "text": (r["summary"] or r["merchant_name"] or r["channel"] or "")[:60],
            })

    # 总额用于计算占比
    total_rows = db.query(
        """SELECT payer_account AS acct, SUM(amount) AS s, COUNT(*) AS c FROM flows
           WHERE COALESCE(excluded,0)=0 AND case_id=? AND payer_account<>'' GROUP BY payer_account""",
        (case_id,),
    )
    for r in total_rows:
        if r["acct"] in agg:
            agg[r["acct"]]["total_out_count"] = r["c"]
            agg[r["acct"]]["total_out_amount"] = r["s"] or 0

    items = []
    for a in agg.values():
        country_list = sorted(a["countries"])
        ratio = safe_div(a["foreign_amount"], a["total_out_amount"]) * 100 if a["total_out_amount"] else 100.0
        if a["foreign_count"] < min_foreign_count:
            continue
        if len(country_list) < min_foreign_countries:
            continue
        if ratio < min_foreign_ratio:
            continue
        items.append({
            "account": a["account"], "name": a["name"],
            "foreign_count": a["foreign_count"],
            "foreign_amount": round(a["foreign_amount"], 2),
            "country_count": len(country_list),
            "countries": country_list,
            "generic_count": a["generic_count"],
            "total_out_count": a["total_out_count"],
            "total_out_amount": round(a["total_out_amount"], 2),
            "ratio_pct": round(ratio, 2),
            "samples": a["samples"],
        })
    items.sort(key=lambda x: (-x["foreign_count"], -x["foreign_amount"]))
    return {
        "items": items[:limit],
        "total": len(items),
        "min_foreign_count": min_foreign_count,
        "min_foreign_countries": min_foreign_countries,
        "min_foreign_ratio": min_foreign_ratio,
    }


# ------------------------------------------------------------------ 开户测卡（测卡 / 小额探针）
def card_probe(
    case_id: int,
    probe_max: float = 1.0,
    window_hours: float = 72,
    min_follow_amount: float = 5000,
    limit: int = 50,
) -> dict:
    """检测「测卡 / 探卡」：账户先出现 ≤1 元（或几元）的试探性小额交易，
    随后/前后时间窗内出现大额交易，疑似开卡后试卡再使用。"""
    window_secs = max(0.5, float(window_hours)) * 3600
    probes: dict[str, list] = defaultdict(list)
    big: dict[str, list] = defaultdict(list)

    for r in db.query(
        "SELECT payer_account, payee_account, payer_name, payee_name, amount, tx_time "
        "FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND amount>0 AND amount<=?",
        (case_id, probe_max),
    ):
        t = _epoch(r["tx_time"])
        for acct in (r["payer_account"], r["payee_account"]):
            if acct:
                probes[acct].append((t, r["tx_time"], r["amount"] or 0,
                                     (r["payer_name"] or "") if acct == r["payee_account"] else (r["payee_name"] or "")))

    for r in db.query(
        "SELECT payer_account, payee_account, amount, tx_time "
        "FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? AND amount>=?",
        (case_id, min_follow_amount),
    ):
        t = _epoch(r["tx_time"])
        for acct in (r["payer_account"], r["payee_account"]):
            if acct:
                big[acct].append((t, r["amount"] or 0))

    # 名称
    names: dict[str, str] = {}
    for r in db.query(
        "SELECT account, name FROM (SELECT payee_account account, MAX(NULLIF(payee_name,'')) name FROM flows "
        "WHERE COALESCE(excluded,0)=0 AND case_id=? GROUP BY payee_account UNION ALL "
        "SELECT payer_account, MAX(NULLIF(payer_name,'')) FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=? "
        "GROUP BY payer_account)",
        (case_id, case_id),
    ):
        if r["account"] and r["name"] and r["account"] not in names:
            names[r["account"]] = r["name"]

    items = []
    for acct, plist in probes.items():
        blist = sorted(big.get(acct, []))
        if not blist:
            continue
        b_epochs = [b[0] for b in blist]
        b_amt = [b[1] for b in blist]
        prefix = [0.0]
        for a in b_amt:
            prefix.append(prefix[-1] + a)
        matched = 0
        total_follow = 0.0
        for t, ttext, pamt, cparty in plist:
            lo = bisect.bisect_left(b_epochs, t - window_secs)
            hi = bisect.bisect_right(b_epochs, t + window_secs)
            if hi > lo:
                matched += 1
                total_follow += prefix[hi] - prefix[lo]
        if matched == 0:
            continue
        items.append({
            "account": acct,
            "name": names.get(acct, ""),
            "probe_count": len(plist),
            "probe_amount": round(sum(p[2] for p in plist), 2),
            "follow_count": matched,
            "follow_amount": round(total_follow, 2),
            "first_probe": min(p[1] for p in plist)[:19],
            "max_probe": round(max(p[2] for p in plist), 2),
            "window_hours": window_hours,
        })
    items.sort(key=lambda x: -x["follow_count"])
    return {"items": items[:limit], "total": len(items), "probe_max": probe_max,
            "window_hours": window_hours, "min_follow_amount": min_follow_amount}


# ------------------------------------------------------------------ 电商交叉
def ecommerce_cross(
    case_id: int,
    address_min_orders: int = 3,
    limit: int = 50,
) -> dict:
    """电商订单 / 店铺与资金流水交叉：
      1) 空壳店 / 仿品牌店，且店主或收款账号出现在流水中；
      2) 收货电话 / 地址在多个订单、多个店铺间撞车（刷单 / 虚假交易）；
      3) 订单号与流水订单号匹配，未匹配订单疑为虚假交易。
    """
    shops = db.query("SELECT * FROM ecommerce_shops WHERE case_id=?", (case_id,))
    trades = db.query("SELECT * FROM ecommerce_trades WHERE case_id=?", (case_id,))

    # 流水侧：姓名 / 账号 / 订单号
    flow_names = set()
    flow_accounts = set()
    flow_order_nos = set()
    for r in db.query(
        "SELECT DISTINCT payer_name, payee_name, payer_account, payee_account, order_no, self_account, self_name "
        "FROM flows WHERE COALESCE(excluded,0)=0 AND case_id=?",
        (case_id,),
    ):
        flow_names.add(r["payer_name"] or "")
        flow_names.add(r["payee_name"] or "")
        flow_names.add(r["self_name"] or "")
        flow_accounts.add(r["payer_account"] or "")
        flow_accounts.add(r["payee_account"] or "")
        flow_accounts.add(r["self_account"] or "")
        if r["order_no"]:
            flow_order_nos.add(r["order_no"])

    empty_shells = brand_like = 0
    shop_items = []
    for s in shops:
        owner = s["owner_name"] or ""
        shell = (s["shop_complete"] or "") in ("裸店", "空壳")
        blike = bool(s["brand_like"])
        matched = []
        if owner and owner in flow_names:
            matched.append(owner)
        if s["zfbid"] and s["zfbid"] in flow_accounts:
            matched.append(s["zfbid"])
        if shell:
            empty_shells += 1
        if blike:
            brand_like += 1
        shop_items.append({
            "shop_name": s["shop_name"] or "", "platform": s["platform"] or "",
            "owner_name": owner, "owner_type": s["owner_type"] or "",
            "zfbid": s["zfbid"] or "", "shop_complete": s["shop_complete"] or "",
            "brand_like": blike, "shell": shell, "matched": matched,
        })

    # 收货信息撞车
    def _cluster(key_col: str, key_value_col: str, min_orders: int):
        groups: dict[str, dict] = {}
        for t in trades:
            key = t[key_value_col]
            if not key:
                continue
            g = groups.setdefault(key, {"key": key, "orders": 0, "shops": set(), "receivers": set(), "amount": 0.0})
            g["orders"] += 1
            if t["shop_account"]:
                g["shops"].add(t["shop_account"])
            if t["receiver_name"]:
                g["receivers"].add(t["receiver_name"])
            g["amount"] += t["amount"] or 0
        out = []
        for g in groups.values():
            if g["orders"] >= min_orders and (len(g["shops"]) >= 2 or len(g["receivers"]) >= 2):
                out.append({
                    "key": g["key"], "orders": g["orders"], "shop_count": len(g["shops"]),
                    "receiver_count": len(g["receivers"]), "amount": round(g["amount"], 2),
                })
        out.sort(key=lambda x: -x["orders"])
        return out

    addr_clusters = _cluster("ship_address", "ship_addr_key", address_min_orders)
    phone_clusters = _cluster("receiver_phone", "receiver_phone_key", address_min_orders)

    # 订单-流水匹配
    matched_orders = 0
    unmatched: list[dict] = []
    for t in trades:
        if (t["order_no"] and t["order_no"] in flow_order_nos) or (t["fund_flow_id"] and db.query_one(
                "SELECT 1 FROM flows WHERE id=?", (t["fund_flow_id"],))):
            matched_orders += 1
        elif len(unmatched) < 20:
            unmatched.append({
                "order_no": t["order_no"] or "", "shop_name": t["shop_name"] or "",
                "payer_name": t["payer_name"] or t["buyer_name"] or "",
                "receiver": t["receiver_name"] or "", "phone": t["receiver_phone"] or "",
                "amount": round(t["amount"] or 0, 2), "time": (t["trade_time"] or "")[:19],
            })

    order_total = len(trades)
    return {
        "shop_total": len(shops),
        "empty_shells": empty_shells,
        "brand_like": brand_like,
        "shops": shop_items[:limit],
        "address_clusters": addr_clusters[:limit],
        "phone_clusters": phone_clusters[:limit],
        "address_min_orders": address_min_orders,
        "order_match": {
            "total": order_total,
            "matched": matched_orders,
            "unmatched": order_total - matched_orders,
            "samples": unmatched,
        },
    }


# ------------------------------------------------------------------ 账户登录
def login_anomaly(
    case_id: int,
    min_ip_accounts: int = 3,
    min_account_ips: int = 3,
    night_start: int = 0,
    night_end: int = 6,
    limit: int = 50,
) -> dict:
    """账户登录日志异常：
      1) 一 IP 登录多账号（共享设备 / 批量操作）；
      2) 一账号多地 / 多 IP 登录（盗号 / 异地登录）；
      3) 深夜异常时段登录。
    """
    rows = db.query("SELECT * FROM login_logs WHERE case_id=? ORDER BY login_time", (case_id,))
    if not rows:
        return {"note": "尚未导入登录日志，请先导入", "total": 0, "ip_clusters": [], "account_clusters": [], "night": []}

    ip_map: dict[str, dict] = {}
    acct_map: dict[str, dict] = {}
    night_map: dict[str, int] = {}
    for r in rows:
        ip = (r["ip"] or "").strip()
        acct = (r["login_account"] or "").strip()
        if ip:
            g = ip_map.setdefault(ip, {"ip": ip, "accounts": set(), "count": 0, "platforms": set()})
            g["accounts"].add(acct or "?")
            g["count"] += 1
            if r["platform"]:
                g["platforms"].add(r["platform"])
        if acct:
            a = acct_map.setdefault(acct, {"account": acct, "name": r["account_name"] or "",
                                           "ips": set(), "count": 0, "platforms": set()})
            a["ips"].add(ip or "?")
            a["count"] += 1
            if r["platform"]:
                a["platforms"].add(r["platform"])
            hour = _hour(r["login_time"])
            if hour is not None and _in_night(hour, night_start, night_end):
                night_map[acct] = night_map.get(acct, 0) + 1

    ip_clusters = [
        {"ip": g["ip"], "account_count": len(g["accounts"]), "count": g["count"],
         "platforms": sorted(g["platforms"]), "accounts": sorted(g["accounts"])[:15]}
        for g in ip_map.values() if len(g["accounts"]) >= min_ip_accounts
    ]
    ip_clusters.sort(key=lambda x: -x["account_count"])

    account_clusters = [
        {"account": a["account"], "name": a["name"], "ip_count": len(a["ips"]), "count": a["count"],
         "platforms": sorted(a["platforms"]), "ips": sorted(a["ips"])[:15]}
        for a in acct_map.values() if len(a["ips"]) >= min_account_ips
    ]
    account_clusters.sort(key=lambda x: -x["ip_count"])

    night = [{"account": k, "name": (acct_map.get(k) or {}).get("name", ""), "night_count": v}
             for k, v in night_map.items() if v >= 1]
    night.sort(key=lambda x: -x["night_count"])

    return {
        "total": len(rows),
        "night_start": night_start,
        "night_end": night_end,
        "ip_clusters": ip_clusters[:limit],
        "ip_cluster_total": len(ip_clusters),
        "account_clusters": account_clusters[:limit],
        "account_cluster_total": len(account_clusters),
        "night": night[:limit],
        "night_total": len(night),
    }


def _hour(ts: str | None) -> int | None:
    try:
        return int(str(ts)[11:13])
    except (ValueError, IndexError):
        return None


def _in_night(hour: int, start: int, end: int) -> bool:
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end
