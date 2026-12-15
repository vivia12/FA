"""SQLite 访问层：连接管理、建库、轻量查询助手。"""
from __future__ import annotations

import os
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("FUND_DATA_DIR", ROOT / "data"))
DB_PATH = DATA_DIR / "fund.db"
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

_local = threading.local()


def ensure_dirs() -> None:
    for sub in ("", "uploads", "exports"):
        (DATA_DIR / sub).mkdir(parents=True, exist_ok=True)


def connect() -> sqlite3.Connection:
    """每个线程一个连接（ThreadingHTTPServer 需要）。"""
    conn = getattr(_local, "conn", None)
    if conn is None:
        ensure_dirs()
        conn = sqlite3.connect(DB_PATH, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA cache_size=-64000")
        _local.conn = conn
    return conn


def close() -> None:
    conn = getattr(_local, "conn", None)
    if conn is not None:
        conn.close()
        _local.conn = None


def init_db() -> None:
    ensure_dirs()
    conn = connect()
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    _migrate(conn)
    conn.commit()


# 旧库升级：schema.sql 里的 CREATE TABLE IF NOT EXISTS 不会给已有表加列
_MIGRATIONS: dict[str, list[tuple[str, str]]] = {
    "cases": [
        ("source", "TEXT"),
        ("filed_at", "TEXT"),
        ("co_handler", "TEXT"),
        ("stage", "TEXT"),
    ],
    "flows": [
        ("order_no", "TEXT"),
        ("payment_type", "TEXT"),
        ("trade_result", "TEXT"),
        ("merchant_name", "TEXT"),
        ("merchant_no", "TEXT"),
        ("self_account", "TEXT"),
        ("self_name", "TEXT"),
        ("self_bank", "TEXT"),
        ("payer_card", "TEXT"),
        ("payee_card", "TEXT"),
        ("cash_flag", "TEXT"),
        ("source_type", "TEXT"),
        ("extra_json", "TEXT"),
        ("flag", "TEXT"),
        ("note", "TEXT"),
        ("excluded", "INTEGER NOT NULL DEFAULT 0"),
    ],
    "import_batches": [
        ("skipped_rows", "INTEGER NOT NULL DEFAULT 0"),
        ("duplicate_rows", "INTEGER NOT NULL DEFAULT 0"),
        ("source_type", "TEXT"),
        ("quality_json", "TEXT"),
        ("source_org", "TEXT"),
        ("subject", "TEXT"),
        ("cert_no", "TEXT"),
        ("cert_date", "TEXT"),
        ("period_start", "TEXT"),
        ("period_end", "TEXT"),
        ("completeness", "TEXT"),
        ("note", "TEXT"),
    ],
}


def _migrate(conn: sqlite3.Connection) -> None:
    for table, columns in _MIGRATIONS.items():
        existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        for name, decl in columns:
            if name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_flow_serial ON flows(case_id, serial_no)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_flow_order ON flows(case_id, order_no)")


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def query(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    return connect().execute(sql, params).fetchall()


def query_one(sql: str, params: tuple = ()) -> sqlite3.Row | None:
    return connect().execute(sql, params).fetchone()


def execute(sql: str, params: tuple = ()) -> int:
    conn = connect()
    cur = conn.execute(sql, params)
    conn.commit()
    return cur.lastrowid


def executemany(sql: str, rows: list[tuple]) -> None:
    conn = connect()
    with conn:
        conn.executemany(sql, rows)


def setting_get(key: str, default: str | None = None) -> str | None:
    row = query_one("SELECT value FROM settings WHERE key = ?", (key,))
    return row["value"] if row else default


def setting_set(key: str, value: str) -> None:
    execute(
        "INSERT INTO settings(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
