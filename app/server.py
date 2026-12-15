"""资金分析系统 · 轻量 HTTP 服务（Python 标准库，无第三方依赖）。

启动： python app/server.py --port 8765
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import sys
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import db  # noqa: E402

# 以 `python app/server.py` 方式运行时，本模块名是 __main__；
# 让 services.* 中的 `from server import route` 复用同一个模块对象，
# 否则路由会被注册到另一份副本上，导致所有接口 404。
if __name__ == "__main__":
    sys.modules.setdefault("server", sys.modules[__name__])

ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
EXPORT_DIR = db.DATA_DIR / "exports"

ROUTES: list[tuple[str, re.Pattern, callable]] = []


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400, detail=None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.detail = detail


def route(method: str, pattern: str):
    compiled = re.compile("^" + pattern + "$")

    def deco(fn):
        ROUTES.append((method.upper(), compiled, fn))
        return fn

    return deco


class Ctx:
    """单次请求上下文。"""

    def __init__(self, path: str, query: dict, body, headers, handler):
        self.path = path
        self.query = query
        self.body = body
        self.headers = headers
        self.handler = handler
        self.params: dict[str, str] = {}

    # --- 参数读取 -------------------------------------------------
    def arg(self, name: str, default=None):
        v = self.query.get(name, default)
        if isinstance(v, list):
            v = v[0]
        return v

    def arg_int(self, name: str, default: int = 0) -> int:
        raw = self.arg(name)
        if raw is None or raw == "":
            return default
        try:
            return int(float(raw))
        except (TypeError, ValueError):
            return default

    def arg_float(self, name: str, default: float | None = None) -> float | None:
        raw = self.arg(name)
        if raw is None or raw == "":
            return default
        try:
            return float(raw)
        except (TypeError, ValueError):
            return default

    def arg_bool(self, name: str, default: bool = False) -> bool:
        raw = self.arg(name)
        if raw is None or raw == "":
            return default
        return str(raw).lower() in {"1", "true", "yes", "on"}

    def json_body(self) -> dict:
        if isinstance(self.body, dict):
            return self.body
        raise ApiError("请求体必须是 JSON", 415)


def json_bytes(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, default=str, separators=(",", ":")).encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    server_version = "FundAnalysis/1.0"
    protocol_version = "HTTP/1.1"

    # --- 基础 ------------------------------------------------------
    def log_message(self, fmt, *args):  # 静默访问日志
        pass

    def _send(self, status: int, payload: bytes, content_type: str, extra: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    def _json(self, obj, status: int = 200):
        self._send(status, json_bytes(obj), "application/json; charset=utf-8")

    def _error(self, message: str, status: int = 400, detail=None):
        self._json({"error": message, "detail": detail}, status)

    # --- 分发 ------------------------------------------------------
    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PATCH(self):
        self._dispatch("PATCH")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def do_HEAD(self):
        self._dispatch("GET")

    def _dispatch(self, method: str):
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)
        query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)

        if path.startswith("/api/"):
            self._handle_api(method, path, query)
            return
        self._handle_static(path)

    def _read_body(self, content_type: str):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return None
        raw = self.rfile.read(length)
        if "application/json" in content_type:
            try:
                return json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise ApiError("JSON 解析失败", 400)
        return raw

    def _handle_api(self, method: str, path: str, query: dict):
        content_type = self.headers.get("Content-Type", "")
        try:
            body = self._read_body(content_type)
        except ApiError as exc:
            self._error(exc.message, exc.status)
            return

        for m, pattern, fn in ROUTES:
            if m != method:
                continue
            match = pattern.match(path)
            if not match:
                continue
            ctx = Ctx(path, query, body, self.headers, self)
            ctx.params = match.groupdict()
            try:
                result = fn(ctx)
            except ApiError as exc:
                self._error(exc.message, exc.status, exc.detail)
                return
            except Exception:  # noqa: BLE001
                traceback.print_exc()
                self._error("服务器内部错误", 500, traceback.format_exc(limit=4))
                return

            if isinstance(result, tuple):
                payload, status = result
            else:
                payload, status = result, 200
            if isinstance(payload, (bytes, bytearray)):
                head = bytes(payload[:64]).lstrip().lower()
                if head.startswith(b"<!doctype") or head.startswith(b"<html"):
                    content_type = "text/html; charset=utf-8"
                else:
                    content_type = "application/octet-stream"
                self._send(status, bytes(payload), content_type)
            else:
                self._json(payload, status)
            return

        self._error(f"接口不存在：{method} {path}", 404)

    def _handle_static(self, path: str):
        if path == "/":
            path = "/index.html"
        # 导出文件下载
        if path.startswith("/download/"):
            name = Path(path[len("/download/"):]).name
            target = (EXPORT_DIR / name).resolve()
            if EXPORT_DIR.resolve() in target.parents and target.is_file():
                data = target.read_bytes()
                ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                ascii_name = "export" + target.suffix
                disposition = (
                    f'attachment; filename="{ascii_name}"; '
                    f"filename*=UTF-8''{urllib.parse.quote(target.name)}"
                )
                self._send(200, data, ctype, {"Content-Disposition": disposition})
            else:
                self._error("文件不存在", 404)
            return

        rel = path.lstrip("/")
        target = (STATIC_DIR / rel).resolve()
        if STATIC_DIR.resolve() in target.parents and target.is_file():
            data = target.read_bytes()
            ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype in {"application/javascript", "application/json"}:
                ctype += "; charset=utf-8"
            self._send(200, data, ctype)
            return

        # SPA 回退
        index = STATIC_DIR / "index.html"
        if index.is_file() and not Path(rel).suffix:
            self._send(200, index.read_bytes(), "text/html; charset=utf-8")
            return
        self._error("资源不存在", 404)


def build_server(host: str, port: int) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    return httpd


def main(argv=None):
    parser = argparse.ArgumentParser(description="资金分析系统")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--seed-demo", action="store_true", help="首次启动时写入演示案件")
    args = parser.parse_args(argv)

    db.init_db()
    import services.api  # noqa: F401  注册全部路由

    if args.seed_demo:
        from services import demo
        demo.ensure_demo_case()

    httpd = build_server(args.host, args.port)
    print(f"资金分析系统已启动: http://{args.host}:{args.port}")
    print(f"数据库: {db.DB_PATH}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
