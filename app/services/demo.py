"""演示案件生成：一条完整的「电诈—洗钱—回流」资金链，覆盖全部分析算法。

链路（也是算法验证的基准）：
    受害人 ──► 一级卡(A*) ──► 二级卡(B*) ──► 过桥账户(P1) ──► 归集卡(G1)
                                                  │
    一级卡 A1 ◄── 中间人(I1) ◄── 主犯(M1) ◄───────┘        ← 资金回流闭环
另含：商户高频高额流水、商户口径的现金对敲、日常背景流水。
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta

import db

CASE_NAME = "演示案例·电诈资金链"
CASE_NO = "DEMO-2026-001"

START = datetime(2026, 9, 1, 9, 0, 0)


def _fmt(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


class Party:
    __slots__ = ("name", "account", "bank")

    def __init__(self, name: str, account: str, bank: str):
        self.name = name
        self.account = account
        self.bank = bank


def _accounts(prefix: str, start: int, count: int) -> list[str]:
    return [f"{prefix}{start + i:04d}" for i in range(count)]


def build_flows() -> tuple[list[dict], dict]:
    rnd = random.Random(20260901)
    flows: list[dict] = []

    def add(t: datetime, payer: Party, payee: Party, amount: float, summary: str,
            channel: str = "网银转账", serial: str | None = None):
        amount = round(amount, 2)
        if amount <= 0:
            return
        flows.append({
            "tx_time": _fmt(t),
            "serial_no": serial or f"S{rnd.randint(10**9, 10**10 - 1)}",
            "amount": amount,
            "payer": payer,
            "payee": payee,
            "summary": summary,
            "channel": channel,
        })

    # ---------------- 主体 ----------------
    victims = [
        Party("张伟", "6217001100000001", "工商银行"),
        Party("李娜", "6217001100000002", "招商银行"),
        Party("王强", "6217001100000003", "农业银行"),
        Party("赵敏", "6217001100000004", "建设银行"),
        Party("陈杰", "6217001100000005", "交通银行"),
        Party("刘洋", "6217001100000006", "中国银行"),
    ]
    lvl1 = [
        Party("李明", "6222020200000001", "工商银行"),
        Party("王芳", "6222020200000002", "农业银行"),
        Party("陈涛", "6222020200000003", "建设银行"),
    ]
    lvl2 = [
        Party("杨帆", "6214830300000001", "招商银行"),
        Party("周涛", "6214830300000002", "中信银行"),
        Party("吴磊", "6214830300000003", "兴业银行"),
        Party("徐静", "6214830300000004", "民生银行"),
        Party("孙鹏", "6214830300000005", "浦发银行"),
        Party("马超", "6214830300000006", "光大银行"),
    ]
    bridge_acct = Party("朱琳", "6228480400000001", "工商银行")
    collect = Party("胡军", "6228480500000001", "农业银行")
    boss = Party("赵德利", "6228480600000001", "建设银行")
    middle = Party("孙丽", "6228480700000001", "招商银行")
    shop_a = Party("演示商贸有限公司", "6228480800000001", "工商银行")
    shop_b = Party("云购电子商务有限公司", "6228480800000002", "中信银行")

    ground_truth = {
        "victims": [p.account for p in victims],
        "level1": [p.account for p in lvl1],
        "level2": [p.account for p in lvl2],
        "bridge": bridge_acct.account,
        "collect": collect.account,
        "boss": boss.account,
        "middle": middle.account,
        "shop_cash": [shop_a.account, boss.account],
        "shop_hot": shop_b.account,
    }

    # ---------------- 1. 受害人 → 一级卡 ----------------
    for i, victim in enumerate(victims):
        day = START + timedelta(days=i * 2 + rnd.randint(0, 1))
        target = lvl1[i % len(lvl1)]
        total = 0.0
        for k in range(rnd.randint(2, 4)):
            amount = rnd.choice([8000, 15000, 30000, 50000, 80000]) * rnd.uniform(0.6, 1.4)
            t = day + timedelta(hours=rnd.randint(1, 8), minutes=rnd.randint(0, 59))
            add(t, victim, target, amount, rnd.choice(["转账", "投资款", "保证金", "刷单垫付"]),
                "手机银行")
            total += amount
        ground_truth.setdefault("victim_total", {})[victim.account] = round(total, 2)

    # ---------------- 2~5. 洗钱链（两轮，使回流闭环在时间上成立） ----------------
    def launder_round(day0: int):
        """一级卡 →(打散) 二级卡 → 过桥 → 归集 → 主犯"""
        for i, src in enumerate(lvl1):
            base = START + timedelta(days=day0 + i, hours=rnd.randint(0, 6))
            targets = rnd.sample(lvl2, k=5)
            total = rnd.uniform(260000, 320000)
            each = total / len(targets)
            for idx, dst in enumerate(targets):
                add(base + timedelta(minutes=idx * rnd.randint(8, 25)), src, dst,
                    each * rnd.uniform(0.94, 1.06), "货款", "批量代付")

        for src in lvl2:
            t = START + timedelta(days=day0 + 3, hours=rnd.randint(0, 8) + 1)
            add(t, src, bridge_acct, rnd.uniform(140000, 160000), "往来款", "网银转账")

        for i in range(8):
            t = START + timedelta(days=day0 + 5, hours=6 + i)
            add(t, bridge_acct, collect, rnd.uniform(108000, 112000), "拆借", "网银转账")

        t = START + timedelta(days=day0 + 6, hours=10)
        add(t, collect, boss, 340000, "借款", "网银转账")
        add(t + timedelta(hours=4), collect, boss, 280000, "还款", "网银转账")

    # 第一轮：受害人资金进入一级卡后开始清洗
    launder_round(3)
    # 回流：主犯 → 中间人 → 一级卡（让资金回到一级卡，形成闭环并进入第二轮）
    add(START + timedelta(days=10, hours=10), boss, middle, 150000, "咨询费", "网银转账")
    add(START + timedelta(days=10, hours=15), boss, middle, 90000, "服务费", "网银转账")
    add(START + timedelta(days=11, hours=10), middle, lvl1[0], 210000, "返点", "网银转账")
    add(START + timedelta(days=11, hours=16), middle, lvl1[1], 60000, "分成", "网银转账")
    # 第二轮：回流资金再次清洗，形成 主犯→中间人→一级卡→…→主犯 的完整环路
    launder_round(12)

    # ---------------- 6. 现金对敲：商户 ↔ 主犯，等额反向 ----------------
    for i in range(3):
        day = START + timedelta(days=14 + i * 3, hours=10 + rnd.randint(0, 4))
        amount = rnd.choice([50000, 80000, 120000])
        add(day, shop_a, boss, amount, "货款", "网银转账")
        add(day + timedelta(hours=rnd.randint(1, 5)), boss, shop_a, amount, "退款", "网银转账")

    # ---------------- 7. 高频高额商户 ----------------
    for day in range(40):
        t0 = START + timedelta(days=12 + day, hours=8)
        for _ in range(rnd.randint(8, 18)):
            amount = rnd.choice([99, 198, 299, 499, 699, 1299, 2599]) * rnd.uniform(0.9, 1.1)
            add(t0 + timedelta(minutes=rnd.randint(0, 600)), shop_b, collect, amount,
                "订单收款", "聚合支付")
        if day % 6 == 0:
            add(t0 + timedelta(hours=9), collect, shop_b, rnd.uniform(50000, 200000), "结算款", "网银转账")

    # ---------------- 8. 背景流水 ----------------
    ordinary = [
        Party("何伟", "6217009900000001", "工商银行"),
        Party("郭静", "6217009900000002", "农业银行"),
        Party("高翔", "6217009900000003", "建设银行"),
        Party("林峰", "6217009900000004", "招商银行"),
        Party("罗静", "6217009900000005", "中国银行"),
        Party("梁超", "6217009900000006", "交通银行"),
    ]
    for i in range(60):
        a, b = rnd.sample(ordinary, 2)
        t = START + timedelta(days=rnd.randint(0, 55), hours=rnd.randint(8, 21), minutes=rnd.randint(0, 59))
        add(t, a, b, rnd.uniform(50, 3000), rnd.choice(["生活费", "还款", "AA", "红包"]), "手机银行")

    flows.sort(key=lambda f: f["tx_time"])
    return flows, ground_truth


def _insert(case_id: int, flows: list[dict]) -> int:
    conn = db.connect()
    rows = []
    for f in flows:
        rows.append((
            case_id, None, f["tx_time"], f["serial_no"], f["amount"], "CNY",
            f["payer"].name, f["payer"].bank, f["payer"].account,
            f["payee"].name, f["payee"].bank, f["payee"].account,
            f["summary"], "", "", f["channel"], None, "",
        ))
    with conn:
        conn.executemany(
            """INSERT INTO flows(case_id, batch_id, tx_time, serial_no, amount, currency,
                 payer_name, payer_bank, payer_account, payee_name, payee_bank, payee_account,
                 summary, dc_flag, direction, channel, balance, remark)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            rows,
        )
    db.execute(
        """INSERT INTO import_batches(case_id, filename, sheet_name, total_rows, imported_rows,
             failed_rows, status, mapping_json, errors_json, created_at)
           VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (case_id, "demo-builtin.xlsx", "演示数据", len(rows), len(rows), 0, "done", "{}", "[]", db.now()),
    )
    return len(rows)


def ensure_demo_case(force: bool = False) -> dict:
    existing = db.query_one("SELECT * FROM cases WHERE case_no = ?", (CASE_NO,))
    if existing and not force:
        count = db.query_one("SELECT COUNT(*) c FROM flows WHERE case_id=?", (existing["id"],))["c"]
        if count:
            return {"case_id": existing["id"], "created": False, "flows": count}

    if existing:
        db.execute("DELETE FROM cases WHERE id=?", (existing["id"],))

    ts = db.now()
    case_id = db.execute(
        """INSERT INTO cases(case_no, name, case_type, region, handler, status, remark, created_at, updated_at)
           VALUES(?,?,?,?,?,?,?,?,?)""",
        (CASE_NO, CASE_NAME, "反诈", "广东省深圳市", "演示账号", "analyzing",
         "内置演示数据：受害人→一级卡→二级卡→过桥→归集→主犯→中间人→回流，含对敲与高频商户。",
         ts, ts),
    )
    flows, ground_truth = build_flows()
    count = _insert(case_id, flows)

    import json

    db.setting_set("demo_ground_truth", json.dumps(ground_truth, ensure_ascii=False))
    return {
        "case_id": case_id,
        "created": True,
        "flows": count,
        "seed_account": ground_truth["boss"],
        "seed_name": "赵德利",
    }
