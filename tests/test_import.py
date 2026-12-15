"""端到端导入测试：上传 → 预览（列映射识别）→ 入库 → 校验。"""
import io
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


def upload(path: Path):
    data = path.read_bytes()
    return request(f"/api/import/upload?filename={path.name}", "POST", data,
                   {"Content-Type": "application/octet-stream"})


def run_case(files):
    status, res = post_json("/api/cases", {"name": "导入测试案", "case_type": "刑侦"})
    assert status == 200, res
    case_id = res["item"]["id"]
    print(f"case_id={case_id}")

    for path in files:
        print(f"\n--- {path.name} ---")
        status, up = upload(path)
        print("upload:", status, up.get("size"), "bytes")
        assert status == 200, up

        status, preview = post_json("/api/import/preview", {"token": up["token"]})
        assert status == 200, preview
        print("header_row:", preview["header_row"], "format:", preview["format"])
        print("headers:", preview["headers"])
        print("mapping:", {k: preview["headers"][v] for k, v in preview["mapping"].items()})
        print("warnings:", preview["warnings"])

        status, commit = post_json("/api/import/commit", {
            "token": up["token"], "case_id": case_id, "sheet": preview["sheet"],
            "mapping": preview["mapping"], "header_row": preview["header_row"], "dedupe": True,
        })
        print("commit:", status, {k: commit[k] for k in ("total", "imported", "failed", "status")})
        if commit.get("errors"):
            print("errors:", commit["errors"][:3])
            raise SystemExit("导入存在失败行")

    status, flows = request(f"/api/flows?case_id={case_id}&size=3")
    print("\nflows total:", flows["total"], "sum:", flows["sum_amount"])
    status, ov = request(f"/api/cases/{case_id}/overview")
    print("overview:", ov["metrics"]["flow_count"], ov["metrics"]["total_amount"])
    return case_id


def main():
    files = [
        ROOT / "samples" / "演示流水_双边.xlsx",
        ROOT / "samples" / "演示流水_单边(银行).xlsx",
        ROOT / "samples" / "演示流水_单边(银行).csv",
    ]
    for path in files:
        assert path.is_file(), f"缺少样例文件：{path}"
    case_id = run_case(files)

    status, _ = request(f"/api/cases/{case_id}", "DELETE")
    print("\n清理测试案件:", status)
    print("IMPORT E2E OK")


if __name__ == "__main__":
    main()
