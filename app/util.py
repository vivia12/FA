"""通用工具：Excel 值清洗、金额/日期解析、数值格式化。"""
from __future__ import annotations

import datetime as _dt
import math
import re

_DATE_PATTERNS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%Y/%m/%d %H:%M:%S",
    "%Y/%m/%d %H:%M",
    "%Y/%m/%d",
    "%Y.%m.%d %H:%M:%S",
    "%Y.%m.%d",
    "%Y%m%d%H%M%S",
    "%Y%m%d %H:%M:%S",
    "%Y%m%d",
    "%Y年%m月%d日 %H:%M:%S",
    "%Y年%m月%d日",
    "%m/%d/%Y %H:%M:%S",
    "%m/%d/%Y",
    "%d/%m/%Y",
)


def clean(value) -> str:
    """单元格值 -> 去空白字符串。"""
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip().replace("\u3000", " ").strip()
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return ""
        if value.is_integer():
            return str(int(value))
        return ("%.10f" % value).rstrip("0").rstrip(".")
    return str(value).strip()


def norm_account(value) -> str:
    """账号：去空格/横线/引号，保留前导 0。"""
    s = clean(value)
    if not s:
        return ""
    s = re.sub(r"[\s'\"`]", "", s)
    s = s.replace("－", "-")
    if re.fullmatch(r"\d+\.0+", s):
        s = s.split(".")[0]
    return s


def parse_amount(value) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            return None
        return round(float(value), 2)
    s = clean(value)
    if not s:
        return None
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg, s = True, s[1:-1]
    s = s.replace(",", "").replace("，", "").replace(" ", "")
    s = re.sub(r"[¥￥$]|元|人民币|RMB|CNY", "", s, flags=re.I)
    if s.startswith("-"):
        neg, s = True, s[1:]
    if s.endswith("-"):
        neg, s = True, s[:-1]
    if s in {"", "-", "--", "/"}:
        return None
    try:
        num = float(s)
    except ValueError:
        m = re.search(r"-?\d+(?:\.\d+)?", s)
        if not m:
            return None
        num = float(m.group(0))
        neg = neg or num < 0
    num = abs(num)
    return round(-num if neg else num, 2)


_EXCEL_EPOCH = _dt.datetime(1899, 12, 30)


def parse_datetime(value, default_year: int | None = None) -> str | None:
    """尽量把各种写法解析成 'YYYY-MM-DD HH:MM:SS'。"""
    if value is None:
        return None
    if isinstance(value, _dt.datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, _dt.date):
        return value.strftime("%Y-%m-%d 00:00:00")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        num = float(value)
        if 20000 < num < 80000:  # Excel 序列日期
            return (_EXCEL_EPOCH + _dt.timedelta(days=num)).strftime("%Y-%m-%d %H:%M:%S")
        if 1_000_000_000_000 < num < 9_999_999_999_999:  # 毫秒时间戳
            return _dt.datetime.fromtimestamp(num / 1000).strftime("%Y-%m-%d %H:%M:%S")
        if 1_000_000_000 < num < 9_999_999_999:  # 秒时间戳
            return _dt.datetime.fromtimestamp(num).strftime("%Y-%m-%d %H:%M:%S")
        value = clean(value)

    s = clean(value)
    if not s:
        return None
    s = s.replace("T", " ").replace("Z", "")
    s = re.sub(r"\.\d+$", "", s)
    s = re.sub(r"(\d{4})年(\d{1,2})月(\d{1,2})日", r"\1-\2-\3", s)

    for fmt in _DATE_PATTERNS:
        try:
            return _dt.datetime.strptime(s, fmt).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue

    # 只有时间（常见于「交易日期 + 交易时间」两列拆分）
    m = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", s)
    if m:
        h, mi, sec = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
        if h < 24 and mi < 60 and sec < 60:
            return f"1970-01-01 {h:02d}:{mi:02d}:{sec:02d}"

    # 只给了 月/日 的情况（部分流水表按交易日分列）
    m = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})", s)
    if m and default_year:
        try:
            return _dt.datetime(default_year, int(m.group(1)), int(m.group(2))).strftime(
                "%Y-%m-%d 00:00:00"
            )
        except ValueError:
            return None

    # 兜底：抽取形如 2026-06-14 的部分
    m = re.search(r"(\d{4})\D(\d{1,2})\D(\d{1,2})(?:\D(\d{1,2})\D(\d{1,2})(?:\D(\d{1,2}))?)?", s)
    if m:
        parts = [int(x) if x else 0 for x in m.groups()]
        try:
            return _dt.datetime(*parts).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None
    return None


def safe_div(a: float, b: float, digits: int = 4) -> float:
    if not b:
        return 0.0
    return round(a / b, digits)


def pct(a: float, b: float, digits: int = 2) -> float:
    return round(a * 100.0 / b, digits) if b else 0.0


def fmt_money(num: float | None, digits: int = 2) -> str:
    if num is None:
        return ""
    return f"{num:,.{digits}f}"


def human_money(num: float | None) -> str:
    """1.2万 / 3.4亿，用于图表标签。"""
    if num is None:
        return ""
    n = float(num)
    sign = "-" if n < 0 else ""
    n = abs(n)
    if n >= 1e8:
        return f"{sign}{n / 1e8:.2f}亿"
    if n >= 1e4:
        return f"{sign}{n / 1e4:.2f}万"
    if n >= 1:
        return f"{sign}{n:,.2f}"
    return f"{sign}{n:.2f}"


def group_key(name: str, account: str) -> str:
    """账户主体唯一键：优先账号，没有账号时退化到姓名。"""
    acct = norm_account(account)
    if acct:
        return "A:" + acct
    nm = clean(name)
    if nm:
        return "N:" + nm
    return ""


def day_of(ts: str) -> str:
    return (ts or "")[:10]


def hours_between(a: str, b: str) -> float:
    try:
        ta = _dt.datetime.strptime(a[:19], "%Y-%m-%d %H:%M:%S")
        tb = _dt.datetime.strptime(b[:19], "%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        return 0.0
    return round((tb - ta).total_seconds() / 3600.0, 3)


def parse_day(value: str | None) -> str | None:
    """'YYYY-MM-DD' -> 当天 00:00:00；也接受完整时间。"""
    if not value:
        return None
    return parse_datetime(value)
