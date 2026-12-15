"""可疑特征扩展测试：佣金抽成、海外消费、开户测卡 + 电商交叉、账户登录。

需服务已启动： python tests/test_analysis_features.py
"""
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent
BASE = "http://127.0.0.1:8765"


def request(path, method="GET", body=None, headers=None):
    url = BASE + urllib.parse.quote(path, safe="/?=&%-_.~:")
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8") or "{}")


def post_json(path, payload):
    return request(path, "POST", json.dumps(payload).encode("utf-8"),
                   {"Content-Type": "application/json"})


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)
    print("  ✓", msg)


def main():
    for item in request("/api/cases")[1].get("items", []):
        if item["name"] == "可疑特征测试":
            request(f"/api/cases/{item['id']}", "DELETE")

    status, res = post_json("/api/cases", {"name": "可疑特征测试", "case_type": "经侦"})
    assert status == 200, res
    case_id = res["item"]["id"]
    print("case", case_id)

    # 1) 导入流水样例（含佣金 / 海外 / 测卡模式）
    status, sample = post_json("/api/import/sample-load", {"name": "可疑特征_样例.csv"})
    assert status == 200, sample
    status, prev = post_json("/api/import/preview", {"token": sample["token"]})
    assert status == 200, prev
    status, commit = post_json("/api/import/commit", {
        "token": sample["token"], "case_id": case_id, "sheet": prev["sheet"],
        "mapping": prev["mapping"], "header_row": prev["header_row"], "dedupe": False,
    })
    assert status == 200, commit
    check(commit.get("imported") == 12, f"导入 12 笔样例流水（实际 {commit.get('imported')}）")

    # 2) 佣金抽成
    print("\n[佣金抽成]")
    status, d = request(f"/api/analysis/commission?case_id={case_id}&min_samples=3&min_inflow=1000")
    assert status == 200, d
    check(d["total"] >= 1, "检出佣金卡")
    hit = next((x for x in d["items"] if x["account"] == "6222COMMISSION"), None)
    check(hit is not None, "佣金卡 6222COMMISSION 命中")
    if hit:
        check(abs(hit["commission_rate"] - 20.0) < 1.0, f"佣金比例约 20%（实际 {hit['commission_rate']}%）")
        check(hit["samples"] >= 3, f"样本数 >= 3（实际 {hit['samples']}）")

    # 3) 海外消费
    print("\n[海外消费]")
    status, d = request(f"/api/analysis/foreign?case_id={case_id}&min_foreign_count=2&min_foreign_ratio=0")
    assert status == 200, d
    hit = next((x for x in d["items"] if x["account"] == "6222OVERSEAS"), None)
    check(hit is not None, "海外卡 6222OVERSEAS 命中")
    if hit:
        check(hit["foreign_count"] >= 3, f"境外笔数 >= 3（实际 {hit['foreign_count']}）")
        check("香港" in hit["countries"] and "澳门" in hit["countries"], f"识别出香港/澳门（实际 {hit['countries']}）")

    # 4) 开户测卡
    print("\n[开户测卡]")
    status, d = request(f"/api/analysis/cardprobe?case_id={case_id}&probe_max=1&min_follow_amount=5000")
    assert status == 200, d
    hit = next((x for x in d["items"] if x["account"] == "6222PROBE"), None)
    check(hit is not None, "探卡账户 6222PROBE 命中")
    if hit:
        check(hit["follow_count"] >= 1, "探测后存在大额交易")

    # 5) 导入电商店铺 / 订单 / 登录日志
    def aux_upload(kind, filename):
        data = (ROOT / "samples" / "aux" / filename).read_bytes()
        return request(f"/api/aux/upload?filename={filename}", "POST", data,
                       {"Content-Type": "application/octet-stream"})

    def aux_commit(kind, filename):
        status, up = aux_upload(kind, filename)
        assert status == 200, up
        status, prev = post_json("/api/aux/preview", {"token": up["token"], "kind": kind})
        assert status == 200, prev
        status, commit = post_json("/api/aux/commit", {
            "token": up["token"], "case_id": case_id, "kind": kind,
            "mapping": prev["mapping"],
        })
        assert status == 200, commit
        return commit

    print("\n[电商/登录数据导入]")
    check(aux_commit("ecommerce_shop", "电商店铺_样例.csv")["imported"] == 3, "导入 3 家店铺")
    check(aux_commit("ecommerce_trade", "电商订单_样例.csv")["imported"] == 4, "导入 4 笔订单")
    check(aux_commit("login", "账户登录_样例.csv")["imported"] == 6, "导入 6 条登录日志")

    # 6) 电商交叉
    print("\n[电商交叉]")
    status, d = request(f"/api/analysis/ecommerce?case_id={case_id}")
    assert status == 200, d
    check(d["shop_total"] == 3, f"店铺总数 3（实际 {d['shop_total']}）")
    check(d["empty_shells"] >= 1, f"空壳店 >= 1（实际 {d['empty_shells']}）")
    check(d["brand_like"] >= 1, f"仿品牌店 >= 1（实际 {d['brand_like']}）")
    check(any(c["key"].endswith("000001") for c in d["phone_clusters"]), "收货电话 13800000001 撞车")
    check(any("西湖区" in c["key"] for c in d["address_clusters"]), "收货地址撞车")

    # 7) 账户登录
    print("\n[账户登录]")
    status, d = request(f"/api/analysis/login?case_id={case_id}&min_ip_accounts=3&min_account_ips=3")
    assert status == 200, d
    check(d["total"] == 6, f"登录日志总数 6（实际 {d['total']}）")
    check(len(d["ip_clusters"]) >= 1, "检出 一IP多账号")
    check(len(d["account_clusters"]) >= 1, "检出 一账号多IP")
    check(any(n["account"] == "acct_A" for n in d["night"]), "检出深夜登录")

    # 清理
    status, _ = request(f"/api/cases/{case_id}", "DELETE")
    check(status == 200, "清理测试案件")
    print("\nANALYSIS FEATURES TESTS OK")


if __name__ == "__main__":
    main()
