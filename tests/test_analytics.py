"""算法单元测试：在临时数据库中构造可控资金链，逐项断言分析结果。

运行： python tests/test_analytics.py
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

TMP = ROOT / "tests" / ".tmp"
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True, exist_ok=True)
os.environ["FUND_DATA_DIR"] = str(TMP)

import db  # noqa: E402

db.init_db()

from services import analytics, imports  # noqa: E402
from util import parse_amount, parse_datetime  # noqa: E402

START = datetime(2026, 1, 1, 9, 0, 0)


def ts(day: int, hour: int = 10) -> str:
    return (START + timedelta(days=day - 1, hours=hour)).strftime("%Y-%m-%d %H:%M:%S")


class Base(unittest.TestCase):
    case_id = 0

    @classmethod
    def setUpClass(cls):
        cls.case_id = db.execute(
            """INSERT INTO cases(case_no, name, case_type, region, handler, status, remark, created_at, updated_at)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            ("T-001", "算法测试案", "刑侦", "测试", "tester", "analyzing", "", db.now(), db.now()),
        )

    @classmethod
    def add(cls, payer, payee, amount, day, hour=10, summary=""):
        db.execute(
            """INSERT INTO flows(case_id, batch_id, tx_time, serial_no, amount, currency,
                 payer_name, payer_bank, payer_account, payee_name, payee_bank, payee_account,
                 summary, dc_flag, direction, channel, balance, remark)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (cls.case_id, None, ts(day, hour), f"S{db.now()}{amount}", amount, "CNY",
             payer[0], "测试银行", payer[1], payee[0], "测试银行", payee[1],
             summary, "", "", "转账", None, ""),
        )


class TestParsing(unittest.TestCase):
    def test_amount(self):
        self.assertEqual(parse_amount("1,234.56"), 1234.56)
        self.assertEqual(parse_amount("¥ 8,000"), 8000.0)
        self.assertEqual(parse_amount("(500)"), -500.0)
        self.assertEqual(parse_amount("1234.5元"), 1234.5)
        self.assertIsNone(parse_amount("--"))
        self.assertEqual(parse_amount(-320.5), -320.5)

    def test_datetime(self):
        self.assertEqual(parse_datetime("2026-01-02 03:04:05"), "2026-01-02 03:04:05")
        self.assertEqual(parse_datetime("2026/1/2 3:04"), "2026-01-02 03:04:00")
        self.assertEqual(parse_datetime("20260102"), "2026-01-02 00:00:00")
        self.assertEqual(parse_datetime("2026年1月2日"), "2026-01-02 00:00:00")
        self.assertEqual(parse_datetime(46000), "2025-12-09 00:00:00")  # Excel 序列日期
        self.assertIsNone(parse_datetime("不是日期"))


class TestNormalizeRow(unittest.TestCase):
    def test_double_sided(self):
        mapping = {"tx_time": 0, "amount": 1, "payer_name": 2, "payer_account": 3,
                   "payee_name": 4, "payee_account": 5}
        row = ["2026-01-02 10:00:00", "1,000.00", "张三", "6222 0001", "李四", "6222 0002"]
        record, err = imports.normalize_row(row, mapping)
        self.assertIsNone(err)
        self.assertEqual(record["payer_account"], "62220001")
        self.assertEqual(record["payee_account"], "62220002")
        self.assertEqual(record["amount"], 1000.0)
        self.assertEqual(record["tx_time"], "2026-01-02 10:00:00")

    def test_single_sided_debit(self):
        mapping = {"tx_date": 0, "tx_time": 1, "self_name": 2, "self_account": 3,
                   "cp_name": 4, "cp_account": 5, "dc_flag": 6, "amount": 7}
        row = ["2026-01-02", "10:30:00", "本方", "A001", "对方", "B002", "借", "500"]
        record, err = imports.normalize_row(row, mapping)
        self.assertIsNone(err)
        self.assertEqual(record["payer_account"], "A001")
        self.assertEqual(record["payee_account"], "B002")
        self.assertEqual(record["direction"], "出")
        self.assertEqual(record["tx_time"], "2026-01-02 10:30:00")

    def test_single_sided_credit(self):
        mapping = {"tx_time": 0, "self_name": 1, "self_account": 2, "cp_name": 3,
                   "cp_account": 4, "dc_flag": 5, "amount": 6}
        row = ["2026-01-02 11:00:00", "本方", "A001", "对方", "B002", "贷", "500"]
        record, err = imports.normalize_row(row, mapping)
        self.assertIsNone(err)
        self.assertEqual(record["payer_account"], "B002")
        self.assertEqual(record["payee_account"], "A001")
        self.assertEqual(record["direction"], "进")

    def test_missing_flag(self):
        mapping = {"tx_time": 0, "self_name": 1, "self_account": 2, "cp_name": 3,
                   "cp_account": 4, "amount": 5}
        row = ["2026-01-02 11:00:00", "本方", "A001", "对方", "B002", "500"]
        _, err = imports.normalize_row(row, mapping)
        self.assertIsNotNone(err)

    def test_bad_amount(self):
        mapping = {"tx_time": 0, "amount": 1, "payer_account": 2, "payee_account": 3}
        _, err = imports.normalize_row(["2026-01-02 11:00:00", "abc", "A1", "B1"], mapping)
        self.assertIsNotNone(err)


class TestChain(Base):
    """构造：受害人→A→(B/C/D 打散)→P(归集)→G→A(回流)，另有对敲与高频账户。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        C = cls.case_id
        cls.V = ("受害人", "V0001")
        cls.A = ("一级卡", "A0001")
        cls.B = ("二级一", "B0001")
        cls.Cc = ("二级二", "B0002")
        cls.D = ("二级三", "B0003")
        cls.P = ("过桥户", "P0001")
        cls.G = ("归集户", "G0001")
        cls.X = ("对敲甲", "X0001")
        cls.Y = ("对敲乙", "Y0001")
        cls.Z = ("高频户", "Z0001")

        cls.add(cls.V, cls.A, 300000, day=1)
        for i, target in enumerate((cls.B, cls.Cc, cls.D)):
            cls.add(cls.A, target, 100000, day=1, hour=11 + i)
        for i, src in enumerate((cls.B, cls.Cc, cls.D)):
            cls.add(src, cls.P, 95000, day=3, hour=10 + i)
        cls.add(cls.P, cls.G, 280000, day=4)
        cls.add(cls.G, cls.A, 90000, day=5)
        # 现金对敲
        cls.add(cls.X, cls.Y, 50000, day=6, hour=10)
        cls.add(cls.Y, cls.X, 50000, day=6, hour=12)
        # 高频账户
        for i in range(60):
            cls.add(cls.Z, cls.G, 100, day=7, hour=9 + (i % 10))

    def test_graph(self):
        data = analytics.build_graph(self.case_id, self.A[1], depth=2)
        ids = {n["id"] for n in data["nodes"]}
        self.assertIn(self.A[1], ids)
        self.assertIn(self.B[1], ids)          # 下游
        self.assertIn(self.V[1], ids)          # 上游
        self.assertGreaterEqual(data["stats"]["edge_count"], 5)

    def test_trace_forward(self):
        data = analytics.trace(self.case_id, self.A[1], "forward", depth=3, window_hours=240)
        levels = {layer["level"]: layer["nodes"] for layer in data["layers"]}
        self.assertEqual(len(levels[1]), 3, "第一层应覆盖 3 个二级卡")
        self.assertTrue(any(n["id"] == self.P[1] for n in levels.get(2, [])), "第二层应出现归集账户")
        self.assertTrue(any(e["target"] == self.G[1] for e in data["edges"]), "第三层应到达归集户")

    def test_trace_backward(self):
        data = analytics.trace(self.case_id, self.P[1], "backward", depth=2, window_hours=240)
        level1 = {n["id"] for n in data["layers"][1]["nodes"]}
        self.assertEqual(level1, {self.B[1], self.Cc[1], self.D[1]})

    def test_backflow(self):
        data = analytics.backflow(self.case_id, self.A[1], depth=5, window_days=30)
        self.assertGreaterEqual(data["stats"]["path_count"], 1)
        chains = [p["node_names"] for p in data["paths"]]
        self.assertTrue(any(len(c) == 5 for c in chains), f"应存在 4 跳闭环：{chains}")
        self.assertLessEqual(data["stats"]["back_ratio"], 100.0)

    def test_backflow_time_order_enforced(self):
        # 反向时间（G 在 A 流出之前就给 A 打钱）不应构成回流
        db.execute(
            """INSERT INTO flows(case_id, tx_time, serial_no, amount, currency, payer_name,
                 payer_account, payee_name, payee_account, summary, dc_flag, direction, channel, remark)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (self.case_id, ts(0, 8), "EARLY", 1000, "CNY", self.G[0], self.G[1],
             self.A[0], self.A[1], "提前打款", "", "", "转账", ""),
        )
        data = analytics.backflow(self.case_id, self.A[1], depth=5, window_days=30)
        for path in data["paths"]:
            self.assertLessEqual(path["start_time"], path["end_time"])

    def test_bridge(self):
        data = analytics.bridge(self.case_id, min_in=50000, limit=10)
        accounts = [x["account"] for x in data["items"]]
        self.assertIn(self.P[1], accounts, "过桥户应被识别")
        item = next(x for x in data["items"] if x["account"] == self.P[1])
        self.assertLess(abs(item["keep_ratio"]), 10, "留存率应接近 0")
        self.assertGreater(item["score"], 60)

    def test_split(self):
        data = analytics.split_aggregate(self.case_id, "split", window_days=7, min_fanout=3, min_amount=1000)
        hubs = {x["hub"]: x for x in data["items"]}
        self.assertIn(self.A[1], hubs)
        self.assertEqual(hubs[self.A[1]]["peer_count"], 3)

    def test_aggregate(self):
        data = analytics.split_aggregate(self.case_id, "aggregate", window_days=7, min_fanout=3, min_amount=1000)
        hubs = {x["hub"]: x for x in data["items"]}
        self.assertIn(self.P[1], hubs, "归集户应被识别")
        self.assertGreaterEqual(hubs[self.P[1]]["peer_count"], 3)

    def test_cashmatch(self):
        data = analytics.cash_match(self.case_id, window_hours=48, tolerance=0.01, min_amount=1000)
        pairs = {(x["account_a"], x["account_b"]) for x in data["items"]}
        self.assertTrue(
            (self.X[1], self.Y[1]) in pairs or (self.Y[1], self.X[1]) in pairs,
            f"应识别对敲账户对，实际：{pairs}",
        )

    def test_frequency(self):
        data = analytics.frequency(self.case_id, "count", 10)
        items = {x["account"]: x for x in data["items"]}
        self.assertIn(self.Z[1], items, "高频账户应出现在排行中")
        top = data["items"][0]
        self.assertIn("高频", top["tags"], "笔数最多的账户应被标记为高频")
        self.assertEqual(top["account"], self.G[1])

    def test_overview_and_ranking(self):
        from services import cases
        overview = cases.overview_data(self.case_id)
        self.assertGreaterEqual(overview["metrics"]["flow_count"], 60)
        ranking = analytics.account_ranking(self.case_id, "amount", 5)
        self.assertTrue(ranking["items"])

    def test_account_profile(self):
        profile = analytics.account_profile(self.case_id, self.P[1])
        self.assertEqual(profile["in_amount"], 285000.0)
        self.assertEqual(profile["out_amount"], 280000.0)
        self.assertEqual(len(profile["top_payers"]), 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
