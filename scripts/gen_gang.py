"""生成 10 人诈骗团伙半年微信流水（双边还原格式）。

每个团伙成员作为「支付帐号」出现数百笔，覆盖归集入账、集中、打散、佣金抽成、
海外消费、测卡试探、回流对敲、高频高额等可疑特征，用于整体走查与压测。
"""
from __future__ import annotations

import csv
import random
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "samples" / "import" / "诈骗团伙_微信流水_半年.csv"

HEADER = ["交易时间", "交易类型", "交易主体的出入账标识", "交易金额", "交易流水号", "支付订单号",
          "付款方的支付帐号", "收款方的支付帐号", "对方户名", "商户名称", "商户号",
          "支付帐号", "查询账号姓名", "摘要"]

# 10 名团伙成员：name, account, role
MEMBERS = [
    ("高伟钦", "wx_gaoweiqin", "头目"),
    ("郑子健", "wx_zhengzijian", "操盘"),
    ("林金美", "wx_linjinmei", "收款卡"),
    ("程红兵", "wx_chenghongbing", "收款卡"),
    ("曹源强", "wx_caoyuanqiang", "收款卡"),
    ("黄林强", "wx_huanglinqiang", "转出"),
    ("欧敬兴", "wx_oujingxing", "转出"),
    ("刘晓峰", "wx_liuxiaofeng", "转出"),
    ("袁炜", "wx_yuanwei", "境外洗白"),
    ("王强", "wx_wangqiang", "佣金卡"),
]

VICTIMS = [f"受害人{i:02d}" for i in range(1, 26)]

# 商户：境外/洗白
MERCHANTS = [
    ("财付通支付科技有限公司", "1000064401"),
    ("香港某跨境商贸有限公司", "HK_MERCHANT_01"),
    ("澳门某某娱乐场", "MACAU_CASINO_01"),
    ("美国某电商平台", "US_MERCHANT_01"),
    ("本地餐饮商户", "LOCAL_SHOP_01"),
]


def main() -> None:
    rnd = random.Random(20261215)
    start = datetime(2026, 1, 1, 0, 0, 0)
    end = datetime(2026, 6, 30, 23, 59, 59)
    span_sec = int((end - start).total_seconds())

    def ts(offset_frac: float = 0.5) -> str:
        t = start + timedelta(seconds=int(span_sec * max(0.0, min(1.0, offset_frac))))
        # 随机加一点抖动到当天
        t = t.replace(hour=rnd.randint(0, 23), minute=rnd.randint(0, 59), second=rnd.randint(0, 59))
        return t.strftime("%Y-%m-%d %H:%M:%S")

    def order() -> str:
        return f"{rnd.randint(1000, 9999)}{rnd.randint(100000, 999999)}{rnd.randint(1000, 9999)}"

    def serial() -> str:
        return f"{rnd.randint(2026, 2026)}{rnd.randint(1, 12):02d}{rnd.randint(1, 28):02d}{rnd.randint(100000000, 999999999)}"

    rows: list[list[str]] = []
    seq = 0

    def emit(idx: int, direction: str, cp_acct: str, cp_name: str, amount: float,
             time_str: str, channel: str, summary: str, merchant_name: str = "", merchant_no: str = ""):
        nonlocal seq
        name, acct, _ = MEMBERS[idx]
        flag = "支出" if direction == "out" else "收入"
        row = ["", "", "", "", "", "", "", "", "", "", "", "", "", ""]
        row[0] = time_str
        row[1] = channel
        row[2] = flag
        row[3] = f"{amount:.2f}"
        row[4] = serial()
        row[5] = order()
        if direction == "out":
            row[7] = cp_acct          # 收款方
            row[8] = cp_name          # 对方户名
            row[9] = merchant_name
            row[10] = merchant_no
        else:
            row[6] = cp_acct          # 付款方
            row[8] = cp_name
            row[9] = merchant_name
            row[10] = merchant_no
        row[11] = acct                 # 支付帐号（本方）
        row[12] = name                 # 查询账号姓名
        row[13] = summary
        rows.append(row)
        seq += 1

    def rand_ts(lo: float, hi: float) -> str:
        return ts(rnd.uniform(lo, hi))

    def plus_hours(time_str: str, hours: float) -> str:
        d = datetime.strptime(time_str, "%Y-%m-%d %H:%M:%S") + timedelta(hours=hours)
        if d > end:
            d = end
        return d.strftime("%Y-%m-%d %H:%M:%S")

    # ---- 1. 三名收款卡：受害人小额入账（归集入账） + 转发给郑子健 ----
    collectors = [2, 3, 4]  # 林金美 / 程红兵 / 曹源强
    for mi in collectors:
        mname, macct, _ = MEMBERS[mi]
        # 受害人入账 ~150 笔
        for _ in range(150):
            v = rnd.choice(VICTIMS)
            emit(mi, "in", f"wx_{v}", v, round(rnd.uniform(100, 3000), 2), rand_ts(0.0, 1.0),
                 "微信转账", f"被骗款项-{rnd.choice(['刷单', '投资', '贷款', '中奖', '退款'])}")
        # 收款卡 → 郑子健 归集 ~180 笔
        for _ in range(180):
            amt = round(rnd.uniform(2000, 20000), 2)
            emit(mi, "out", "wx_zhengzijian", "郑子健", amt, rand_ts(0.0, 1.0),
                 "微信转账", "归集上缴")
        # 测卡试探：0.01 / 0.1 / 1 元小额
        for probe in (0.01, 0.1, 1.0, 0.01, 0.5):
            emit(mi, "in", f"wx_probe_{rnd.randint(1, 9)}", "未知测试源", probe, rand_ts(0.0, 1.0),
                 "微信转账", "试卡")

    # ---- 2. 郑子健：接收归集 + 集中给高伟钦 + 打散给三名转出 ----
    zj = 1
    for _ in range(270):
        src = rnd.choice(collectors)
        emit(zj, "in", MEMBERS[src][1], MEMBERS[src][0], round(rnd.uniform(2000, 20000), 2),
             rand_ts(0.0, 1.0), "微信转账", "归集到账")
    for _ in range(80):   # 集中给高伟钦
        emit(zj, "out", "wx_gaoweiqin", "高伟钦", round(rnd.uniform(10000, 80000), 2),
             rand_ts(0.0, 1.0), "微信转账", "集中上缴")
    for mi in [5, 6, 7]:  # 打散给三名转出
        for _ in range(40):
            emit(zj, "out", MEMBERS[mi][1], MEMBERS[mi][0], round(rnd.uniform(3000, 15000), 2),
                 rand_ts(0.0, 1.0), "微信转账", "拆分散出")
    # 回流对敲：郑子健 <-> 高伟钦 等额反向，时间有序（可检出回流闭环）
    for _ in range(20):
        amt = round(rnd.uniform(5000, 50000), 2)
        t0 = rand_ts(0.1, 0.9)
        t1 = plus_hours(t0, rnd.uniform(1, 6))
        emit(0, "out", "wx_zhengzijian", "郑子健", amt, t0, "微信转账", "走账")
        emit(zj, "out", "wx_gaoweiqin", "高伟钦", amt, t1, "微信转账", "回流")

    # ---- 3. 高伟钦：接收集中 + 大额转出 / 商户洗白 ----
    for _ in range(100):
        emit(0, "in", "wx_zhengzijian", "郑子健", round(rnd.uniform(10000, 80000), 2),
             rand_ts(0.0, 1.0), "微信转账", "集中到账")
    for _ in range(140):
        cp = rnd.choice(MEMBERS[5:9])
        emit(0, "out", cp[1], cp[0], round(rnd.uniform(20000, 200000), 2),
             rand_ts(0.0, 1.0), "微信转账", "下发/洗白")
    for _ in range(90):
        mn, mno = rnd.choice(MERCHANTS)
        emit(0, "out", mno, mn, round(rnd.uniform(5000, 120000), 2), rand_ts(0.0, 1.0),
             "消费", "商户结算", mn, mno)

    # ---- 4. 两名转出成员：接郑子健拆分 → 转给袁炜/商户/高伟钦 ----
    for mi in [6, 7]:
        mname, macct, _ = MEMBERS[mi]
        for _ in range(150):
            emit(mi, "in", "wx_zhengzijian", "郑子健", round(rnd.uniform(3000, 15000), 2),
                 rand_ts(0.0, 1.0), "微信转账", "拆分到账")
        for _ in range(150):
            cp = rnd.choice([MEMBERS[8], MERCHANTS[0], MERCHANTS[1], MEMBERS[0]])
            if cp is MERCHANTS[0] or cp is MERCHANTS[1]:
                emit(mi, "out", cp[1], cp[0], round(rnd.uniform(3000, 20000), 2), rand_ts(0.0, 1.0),
                     "消费", "商户结算", cp[0], cp[1])
            else:
                emit(mi, "out", cp[1], cp[0], round(rnd.uniform(3000, 20000), 2), rand_ts(0.0, 1.0),
                     "微信转账", "转发")

    # ---- 4b. 黄林强（过桥卡）：郑子健大额进 → 97% 快速转给高伟钦，另加等额小额进出平衡 ----
    for i in range(60):
        amt = round(rnd.uniform(50000, 150000), 2)
        t_in = ts(i / 60)
        t_out = plus_hours(t_in, rnd.uniform(1, 30))
        emit(5, "in", "wx_zhengzijian", "郑子健", amt, t_in, "微信转账", "过桥入账")
        emit(5, "out", "wx_gaoweiqin", "高伟钦", round(amt * 0.97, 2), t_out, "微信转账", "过桥转出")
    for _ in range(150):
        small_in = round(rnd.uniform(3000, 15000), 2)
        t_in = rand_ts(0.0, 1.0)
        t_out = plus_hours(t_in, rnd.uniform(0.5, 24))
        emit(5, "in", "wx_zhengzijian", "郑子健", small_in, t_in, "微信转账", "拆分到账")
        emit(5, "out", "wx_oujingxing", "欧敬兴", round(small_in * 0.98, 2), t_out, "微信转账", "转发")

    # ---- 5. 王强（佣金卡）：收大额 → 稳比转出 80%，抽留 20%（逐日固定时间，1:1）----
    base_day = datetime(2026, 1, 3, 12, 0, 0)
    for i in range(180):
        amt = round(rnd.uniform(10000, 50000), 2)
        t_in = (base_day + timedelta(days=i)).strftime("%Y-%m-%d %H:%M:%S")
        t_out = (base_day + timedelta(days=i, hours=2)).strftime("%Y-%m-%d %H:%M:%S")
        emit(9, "in", f"wx_{rnd.choice(MEMBERS[6:8])[0]}", rnd.choice(MEMBERS[6:8])[0], amt,
             t_in, "微信转账", "代收")
        emit(9, "out", "wx_gaoweiqin", "高伟钦", round(amt * 0.8, 2), t_out,
             "微信转账", "抽成后上缴")

    # ---- 6. 袁炜（境外洗白）：境外消费 ----
    for _ in range(120):
        emit(8, "in", f"wx_{rnd.choice(MEMBERS[5:8])[0]}", rnd.choice(MEMBERS[5:8])[0],
             round(rnd.uniform(5000, 40000), 2), rand_ts(0.0, 1.0), "微信转账", "洗白入账")
    foreign = [
        ("HK_MERCHANT_01", "香港某跨境商贸有限公司", "香港商户 港币消费"),
        ("MACAU_CASINO_01", "澳门某某娱乐场", "澳门娱乐场 澳门币消费"),
        ("US_MERCHANT_01", "美国某电商平台", "境外消费 美元"),
        ("US_MERCHANT_01", "美国某电商平台", "海外购 跨境支付"),
    ]
    for _ in range(180):
        acct, name, summary = rnd.choice(foreign)
        emit(8, "out", acct, name, round(rnd.uniform(1000, 50000), 2), rand_ts(0.0, 1.0),
             "消费", summary, name, acct)

    # 写文件
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)
        writer.writerows(rows)

    per = {}
    for name, acct, _ in MEMBERS:
        per[acct] = 0
    for row in rows:
        per[row[11]] = per.get(row[11], 0) + 1
    print("总流水", len(rows))
    for name, acct, _ in MEMBERS:
        print(f"  {name} ({acct}): {per[acct]} 笔")


if __name__ == "__main__":
    main()
