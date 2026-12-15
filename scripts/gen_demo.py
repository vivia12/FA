"""生成演示用流水文件：双边 Excel、单边银行流水 Excel（去掉表头前缀行）。

用法： python scripts/gen_demo.py
输出： samples/演示流水_双边.xlsx
       samples/演示流水_单边(银行).xlsx
       samples/演示流水_单边(银行).csv
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

from openpyxl import Workbook  # noqa: E402

from services.demo import build_flows  # noqa: E402

OUT = ROOT / "samples"
OUT.mkdir(parents=True, exist_ok=True)


def write_double(flows) -> Path:
    wb = Workbook(write_only=True)
    ws = wb.create_sheet("资金流水")
    ws.append(["交易时间", "流水号", "金额(元)", "付款人", "付款银行", "付款账号",
               "收款人", "收款银行", "收款账号", "业务标注", "交易类型"])
    for f in flows:
        ws.append([
            f["tx_time"], f["serial_no"], f["amount"],
            f["payer"].name, f["payer"].bank, f["payer"].account,
            f["payee"].name, f["payee"].bank, f["payee"].account,
            f["summary"], f["channel"],
        ])
    path = OUT / "演示流水_双边.xlsx"
    wb.save(path)
    return path


def write_single(flows) -> Path:
    wb = Workbook(write_only=True)
    ws = wb.create_sheet("账户明细")
    # 银行导出常见格式：表头前有标题行
    ws.append(["账户明细查询结果（保密）"])
    ws.append([])
    ws.append(["交易日期", "交易时间", "本方户名", "本方账号", "对方户名", "对方账号",
               "借贷标志", "交易金额", "余额", "摘要"])
    for index, f in enumerate(flows):
        # 交替从付款方（借）与收款方（贷）的账单视角生成，覆盖两种解析分支
        if index % 3 == 2:
            self_party, other, flag = f["payee"], f["payer"], "贷"
        else:
            self_party, other, flag = f["payer"], f["payee"], "借"
        ws.append([
            f["tx_time"][:10], f["tx_time"][11:], self_party.name, self_party.account,
            other.name, other.account, flag, f["amount"],
            round(f["amount"] * 1.1, 2), f["summary"],
        ])
    path = OUT / "演示流水_单边(银行).xlsx"
    wb.save(path)
    return path


def write_single_csv(flows) -> Path:
    path = OUT / "演示流水_单边(银行).csv"
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["交易日期", "交易时间", "本方户名", "本方账号", "对方户名",
                         "对方账号", "借贷标志", "交易金额", "摘要"])
        for f in flows:
            writer.writerow([
                f["tx_time"][:10], f["tx_time"][11:], f["payer"].name, f["payer"].account,
                f["payee"].name, f["payee"].account, "借", f["amount"], f["summary"],
            ])
    return path


def main():
    flows, _ = build_flows()
    print("flows:", len(flows))
    for path in (write_double(flows), write_single(flows), write_single_csv(flows)):
        print("written:", path, path.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
