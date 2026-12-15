"""资金流水导入：文件解析、表头识别、列映射、规范化入库。

设计目标：对任意来源的流水表都尽量「导入得进来、字段不丢」。
  - 双边流水：付款方 + 收款方两侧齐全；
  - 单边流水：本方 + 对方 + 借贷/出入账标志；
  - 微信/财付通专项：支持「支付帐号 / 商户名称 / 出入账标识」等字段，
    并在出账、入账、提现、手续费等不同交易类型下正确还原收付双方；
  - 未识别的列原样保存到 flows.extra_json，不丢字段；
  - 列映射按表头指纹记忆（import_templates），同格式文件下次自动套用；
  - 支持一次提交多个文件（files），逐个独立入库、互不影响。
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import traceback
import uuid
from pathlib import Path

import db
from server import ApiError, route
from util import clean, norm_account, parse_amount, parse_datetime

UPLOAD_DIR = db.DATA_DIR / "uploads"
SAMPLES_DIR = db.ROOT / "samples" / "import"
MAX_PREVIEW_ROWS = 12
SCAN_ROWS = 200            # 预览/判断数据行时最多扫描的行数
INSERT_CHUNK = 2000
MAX_UPLOAD_BYTES = 200 * 1024 * 1024

PLACEHOLDERS = {"-", "--", "—", "——", "－", "/", "\\", "无", "空", "N/A", "NA", "NULL", "None", "0.0"}

PROFILE_LABELS = {"wechat": "微信/财付通流水", "bank": "银行流水", "generic": "通用流水"}

# ---------------------------------------------------------------- 字段定义
# 每个规范字段（canonical field）对应一个 flows 列；aliases 是常见表头写法。
FIELD_DEFS: list[dict] = [
    {"key": "tx_time", "label": "交易时间", "required": True,
     "aliases": ["交易时间", "交易日期时间", "交易发生时间", "发生时间", "记账时间", "交易时刻",
                 "时间", "交易时分", "交易时间戳", "交易完成时间"]},
    {"key": "tx_date", "label": "交易日期（仅日期）", "required": False,
     "aliases": ["交易日期", "记账日期", "入账日期", "日期", "交易日", "业务日期", "发生日期"]},
    {"key": "tx_clock", "label": "交易时刻（仅时间）", "required": False, "aliases": []},
    {"key": "serial_no", "label": "交易流水号", "required": False,
     "aliases": ["交易流水号", "流水号", "交易序号", "业务流水号", "银行流水号", "交易编号",
                 "流水", "交易参考号", "核心流水号"]},
    {"key": "order_no", "label": "订单号", "required": False,
     "aliases": ["支付订单号", "订单号", "交易订单号", "商户订单号", "业务订单号", "外部订单号", "订单编号"]},
    {"key": "amount", "label": "交易金额", "required": True,
     "aliases": ["交易金额", "金额", "发生额", "交易发生额", "转账金额", "发生金额", "人民币金额",
                 "交易额", "金额元", "交易金额元", "资金额", "交易本金", "记账金额"]},
    {"key": "currency", "label": "币种", "required": False,
     "aliases": ["币种", "货币", "货币类型", "交易币种"]},
    {"key": "direction", "label": "进出方向", "required": False,
     "aliases": ["交易主体的出入账标识", "出入账标识", "出入账标志", "交易方向", "资金方向",
                 "方向", "进出", "收付", "进出账标志", "收付标识", "收支方向"]},
    {"key": "dc_flag", "label": "借贷标志", "required": False,
     "aliases": ["借贷标志", "借贷方向", "借贷", "收付标志", "收支标志", "进出标志", "借贷标识", "借/贷"]},
    {"key": "self_name", "label": "本方户名", "required": False,
     "aliases": ["查询账号姓名", "本方户名", "本方姓名", "户名", "账户名称", "客户名称", "账户名",
                 "开户名称", "主体名称", "账户开户名"]},
    {"key": "self_account", "label": "本方账号", "required": False,
     "aliases": ["查询账号", "支付帐号", "支付账号", "本方账号", "本方卡号", "本方账户", "客户账号",
                 "交易卡号", "查询账户", "账号", "卡号", "账户", "账号卡号", "主账号"]},
    {"key": "self_bank", "label": "本方开户行", "required": False,
     "aliases": ["账号开户行", "本方开户行", "开户行", "开户银行", "本方行名", "账户开户行"]},
    {"key": "cp_name", "label": "对方户名", "required": False,
     "aliases": ["对方账号姓名", "对方户名", "对方姓名", "对手户名", "对方名称", "交易对手户名",
                 "对方账户名称", "对手方名称", "对方账户名", "对方"]},
    {"key": "cp_account", "label": "对方账号", "required": False,
     "aliases": ["对方账号卡号", "对方账号", "对手账号", "对方账户", "对手方账号", "对方卡号",
                 "交易对手账号", "对方账号/卡号"]},
    {"key": "cp_bank", "label": "对方开户行", "required": False,
     "aliases": ["对方账号开户行", "对方开户行", "对方银行", "对手行", "对方行名", "交易对手开户行", "对方银行名称"]},
    {"key": "payer_name", "label": "付款人", "required": False,
     "aliases": ["付款人", "付款方", "付款人姓名", "付款方户名", "付方户名", "付款账户名称",
                 "出账人", "付款户名", "付款方名称", "付款账户名"]},
    {"key": "payer_account", "label": "付款账号", "required": False,
     "aliases": ["付款方的支付帐号", "付款方的支付账号", "付款账号", "付款卡号", "付款人账号", "付款方账号",
                 "付方账号", "付款账户", "出账账号", "付款人卡号", "付款方账户"]},
    {"key": "payer_card", "label": "付款银行卡号", "required": False,
     "aliases": ["付款方银行卡所属银行卡号", "付款方银行卡号", "付款银行卡号", "付款方卡号", "付款卡"]},
    {"key": "payer_bank", "label": "付款银行", "required": False,
     "aliases": ["付款方银行卡所属银行名称", "付款银行", "付款方银行名称", "付款行", "付款方开户行",
                 "付方开户行", "付款开户行", "付款方银行卡所属银行"]},
    {"key": "payee_name", "label": "收款人", "required": False,
     "aliases": ["收款人", "收款方", "收款人姓名", "收款方户名", "收方户名", "收款账户名称",
                 "进账人", "收款户名", "收款方名称", "收款账户名"]},
    {"key": "payee_account", "label": "收款账号", "required": False,
     "aliases": ["收款方的支付帐号", "收款方的支付账号", "收款账号", "收款卡号", "收款人账号", "收款方账号",
                 "收方账号", "收款账户", "进账账号", "收款人卡号", "收款方账户"]},
    {"key": "payee_card", "label": "收款银行卡号", "required": False,
     "aliases": ["收款方银行卡所属银行卡号", "收款方银行卡号", "收款银行卡号", "收款方卡号", "收款卡"]},
    {"key": "payee_bank", "label": "收款银行", "required": False,
     "aliases": ["收款方银行卡所属银行名称", "收款银行", "收款方银行名称", "收款行", "收款方开户行",
                 "收方开户行", "收款开户行", "收款方银行卡所属银行"]},
    {"key": "merchant_name", "label": "商户名称", "required": False,
     "aliases": ["商户名称", "特约商户名称", "商户全称", "收款商户名称", "商户户名"]},
    {"key": "merchant_no", "label": "商户号", "required": False,
     "aliases": ["商户号", "商户编号", "特约商户号", "商户代码"]},
    {"key": "summary", "label": "业务标注/摘要", "required": False,
     "aliases": ["交易摘要", "摘要", "业务标注", "用途", "交易用途", "附言", "说明", "交易说明",
                 "交易描述", "备注摘要", "摘要说明", "交易附言"]},
    {"key": "channel", "label": "交易类型/渠道", "required": False,
     "aliases": ["交易类型", "交易渠道", "渠道", "交易方式", "交易种类", "业务类型", "交易类别"]},
    {"key": "payment_type", "label": "支付类型", "required": False,
     "aliases": ["支付类型", "支付方式", "付款方式", "支付渠道", "支付产品"]},
    {"key": "trade_result", "label": "交易结果", "required": False,
     "aliases": ["交易结果", "交易状态", "处理结果", "交易结论"]},
    {"key": "cash_flag", "label": "现金标志", "required": False,
     "aliases": ["现金标志", "现转标志", "现金/转账", "现转类型"]},
    {"key": "balance", "label": "余额", "required": False,
     "aliases": ["交易余额", "账户余额", "余额", "交易后余额", "当前余额", "本次余额", "可用余额"]},
    {"key": "remark", "label": "备注", "required": False,
     "aliases": ["备注", "附注", "注释", "交易备注", "备注信息"]},
]

FIELD_MAP = {f["key"]: f for f in FIELD_DEFS}
REQUIRED_FIELDS = [f["key"] for f in FIELD_DEFS if f["required"]]
FIELD_ORDER = {f["key"]: i for i, f in enumerate(FIELD_DEFS)}
SIDE_KEYS = (
    "payer_account", "payer_name", "payee_account", "payee_name",
    "self_account", "self_name", "cp_account", "cp_name",
)

IN_KEYS = {"进", "入", "收入", "收", "贷", "贷记", "转入", "入账", "进账", "c", "cr", "credit", "+", "1", "2"}
OUT_KEYS = {"出", "支", "支出", "付", "借", "借记", "转出", "出账", "付款", "d", "dr", "debit", "-", "0"}


def _norm_header(text: str) -> str:
    s = clean(text)
    s = s.replace("（", "(").replace("）", ")").replace("：", ":")
    s = s.replace("帐", "账")           # 「支付帐号」与「支付账号」视为同一写法
    s = re.sub(r"[\s_\-/\\|]", "", s)
    s = s.replace("(", "").replace(")", "")
    return s.lower()


def _norm_aliases(field: dict) -> list[str]:
    return [_norm_header(a) for a in field["aliases"] if _norm_header(a)]


_NORM_ALIASES = {f["key"]: _norm_aliases(f) for f in FIELD_DEFS}

# 字段匹配排除词：防止「收款方银行卡所属银行机构编码」被当成收款人、
# 「账号开户行」被当成账号之类的误判。匹配规则：表头含排除词则不走该字段
# （人名字段对「姓名 / 名称 / 户名」例外）。
_NAME_FIELDS = {"payer_name", "payee_name", "self_name", "cp_name"}
_NAME_BAD = ("编码", "银行", "机构", "网点", "开户", "流水", "订单", "金额", "余额", "时间", "结果",
             "状态", "类型", "摘要", "备注", "证件", "电话", "手机", "地址", "ip", "mac", "设备",
             "渠道", "账号", "帐号", "卡号", "账户")
_ACCOUNT_BAD = ("姓名", "名称", "户名", "开户", "机构", "编码", "网点", "时间", "金额", "余额", "摘要",
                "备注", "类型", "状态", "结果", "渠道", "电话", "手机", "地址", "ip", "mac", "设备",
                "证件", "流水", "订单")
_CARD_BAD = ("姓名", "名称", "户名", "开户", "机构", "编码", "网点", "时间", "金额", "余额", "摘要",
             "备注", "类型", "状态", "结果", "渠道", "地址", "ip", "mac", "设备", "电话", "手机")
_BANK_BAD = ("时间", "金额", "余额", "流水", "订单", "摘要", "备注", "类型", "状态", "结果", "渠道",
             "证件", "地址", "ip", "mac", "设备", "电话", "手机", "编码")
_MERCHANT_BAD = ("编码", "机构", "网点", "开户", "时间", "金额", "余额", "摘要", "备注", "类型",
                 "状态", "结果", "渠道", "银行", "设备", "地址")
_FIELD_EXCLUDES = {
    **{k: _NAME_BAD for k in _NAME_FIELDS},
    **{k: _ACCOUNT_BAD for k in ("payer_account", "payee_account", "self_account", "cp_account")},
    **{k: _CARD_BAD for k in ("payer_card", "payee_card")},
    **{k: _BANK_BAD for k in ("payer_bank", "payee_bank", "self_bank", "cp_bank")},
    **{k: _MERCHANT_BAD for k in ("merchant_name", "merchant_no")},
}


# ---------------------------------------------------------------- 文件读取
class TableSource:
    """统一 xlsx / csv 的读取。"""

    def __init__(self, path: Path, sheet: str | None = None):
        self.path = path
        self.suffix = path.suffix.lower()
        self.sheet = sheet
        self.kind = "xlsx" if self.suffix in {".xlsx", ".xlsm"} else "csv"
        if self.suffix == ".xls":
            raise ApiError("暂不支持 .xls 旧格式，请在 Excel 中另存为 .xlsx 后再导入")
        if self.kind == "xlsx":
            try:
                import openpyxl  # noqa: F401
            except ImportError:  # pragma: no cover
                raise ApiError("缺少 openpyxl，无法解析 Excel；请改用 CSV 导入", 500)

    def sheet_names(self) -> list[str]:
        if self.kind != "xlsx":
            return [self.path.name]
        import openpyxl

        wb = openpyxl.load_workbook(self.path, read_only=True, data_only=True)
        try:
            return list(wb.sheetnames)
        finally:
            wb.close()

    def rows(self):
        """逐行产出 tuple 单元格值。"""
        if self.kind == "xlsx":
            import openpyxl

            wb = openpyxl.load_workbook(self.path, read_only=True, data_only=True)
            try:
                ws = wb[self.sheet] if self.sheet and self.sheet in wb.sheetnames else wb[wb.sheetnames[0]]
                for row in ws.iter_rows(values_only=True):
                    yield tuple(row)
            finally:
                wb.close()
        else:
            yield from self._csv_rows()

    def _csv_rows(self):
        raw = self.path.read_bytes()
        text = None
        for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk", "utf-16"):
            try:
                text = raw.decode(enc)
                break
            except (UnicodeDecodeError, UnicodeError):
                continue
        if text is None:
            text = raw.decode("utf-8", errors="replace")
        sample = text[:8000]
        delimiter = ","
        try:
            delimiter = csv.Sniffer().sniff(sample, delimiters=",\t;|").delimiter
        except csv.Error:
            delimiter = "\t" if sample.count("\t") > sample.count(",") else ","
        reader = csv.reader(io.StringIO(text), delimiter=delimiter)
        for row in reader:
            yield tuple(row)


def _read_rows(src: TableSource, limit: int) -> list[tuple]:
    out = []
    for i, row in enumerate(src.rows()):
        out.append(row)
        if i + 1 >= limit:
            break
    return out


def _sheet_summaries(path: Path) -> list[dict]:
    """列出工作表，并快速判断每个表是否有数据（最多扫 30 行）。"""
    src = TableSource(path)
    if src.kind != "xlsx":
        return [{"name": path.name, "header_row": None, "has_data": None}]
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    infos = []
    try:
        for name in wb.sheetnames[:30]:
            ws = wb[name]
            rows = []
            for i, row in enumerate(ws.iter_rows(values_only=True)):
                rows.append(tuple(row))
                if i >= 29:
                    break
            if not rows:
                infos.append({"name": name, "header_row": None, "has_data": False})
                continue
            hidx = _detect_header(rows)
            has = any(any(clean(c) for c in r) for r in rows[hidx + 1:])
            infos.append({"name": name, "header_row": hidx + 1, "has_data": has})
    finally:
        wb.close()
    return infos


# ---------------------------------------------------------------- 表头与映射
def _score_alias(header_norm: str, alias_norm: str) -> int:
    if not header_norm or not alias_norm:
        return 0
    if header_norm == alias_norm:
        return 1000 + len(alias_norm)
    if alias_norm.startswith(header_norm) or header_norm.startswith(alias_norm):
        if min(len(header_norm), len(alias_norm)) >= 2:
            return 700 + min(len(header_norm), len(alias_norm))
        return 0
    if len(alias_norm) >= 3 and alias_norm in header_norm:
        return 500 + len(alias_norm)
    if len(header_norm) >= 3 and header_norm in alias_norm:
        return 400 + len(header_norm)
    return 0


def _match_field(header_norm: str, field_key: str) -> int:
    bad = _FIELD_EXCLUDES.get(field_key)
    if bad:
        # 人名字段允许「账号/卡号 + 姓名」这类表头（如「对方账号姓名」）
        allow = field_key in _NAME_FIELDS and any(t in header_norm for t in ("姓名", "名称", "户名"))
        if not allow and any(t in header_norm for t in bad):
            return 0
    best = 0
    for alias in _NORM_ALIASES[field_key]:
        best = max(best, _score_alias(header_norm, alias))
    return best


def _detect_header(rows: list[tuple]) -> int:
    best_idx, best_score = 0, 0
    for idx, row in enumerate(rows[:12]):
        cells = [_norm_header(c) for c in row if clean(c)]
        if not cells:
            continue
        score = 0
        for cell in cells:
            top = 0
            for f in FIELD_DEFS:
                top = max(top, _match_field(cell, f["key"]))
            if top >= 700:
                score += 3
            elif top >= 400:
                score += 1
        if score > best_score:
            best_idx, best_score = idx, score
    return best_idx


def suggest_mapping(headers: list[str]) -> dict[str, int]:
    """全局贪心：按匹配分数从高到低分配，每列最多映射一个字段。

    先算所有 (字段, 列) 的分数再统一排序，避免「支付账号」被「付款方的支付帐号」抢走。
    """
    heads = [_norm_header(h) for h in headers]
    scored: list[tuple[int, int, int, str]] = []
    for idx, h in enumerate(heads):
        if not h:
            continue
        for f in FIELD_DEFS:
            score = _match_field(h, f["key"])
            if score > 0:
                scored.append((-score, idx, FIELD_ORDER[f["key"]], f["key"]))
    scored.sort()
    mapping: dict[str, int] = {}
    used: set[int] = set()
    for _, idx, _, key in scored:
        if key in mapping or idx in used:
            continue
        mapping[key] = idx
        used.add(idx)
    return mapping


def detect_profile(headers: list[str]) -> str:
    hs = {_norm_header(h) for h in headers if clean(h)}
    wechat_markers = ["支付订单号", "交易主体的出入账标识", "付款方的支付账号", "收款方的支付账号",
                      "支付账号", "商户名称", "出入账标识"]
    bank_markers = ["查询账号", "查询账号姓名", "借贷标志", "对方账号卡号", "对方账号姓名",
                    "交易网点名称", "账号开户行"]
    w = sum(1 for m in wechat_markers if m in hs)
    b = sum(1 for m in bank_markers if m in hs)
    if w >= 2 and w >= b:
        return "wechat"
    if b >= 2:
        return "bank"
    return "generic"


def describe_format(mapping: dict) -> str:
    has_payer = "payer_account" in mapping or "payer_name" in mapping
    has_payee = "payee_account" in mapping or "payee_name" in mapping
    has_self = "self_account" in mapping or "self_name" in mapping
    has_cp = "cp_account" in mapping or "cp_name" in mapping
    if has_payer and has_payee:
        return "double"
    if has_self and has_cp:
        return "single"
    if has_payer or has_payee:
        return "double"
    return "unknown"


def _extra_columns(headers: list[str], mapping: dict) -> list[tuple[int, str]]:
    used = set(mapping.values())
    occurrence: dict[str, int] = {}
    cols: list[tuple[int, str]] = []
    for idx, header in enumerate(headers):
        label = clean(header)
        if not label:
            continue
        occurrence[label] = occurrence.get(label, 0) + 1
        if idx in used:
            continue
        key = label if occurrence[label] == 1 else f"{label}#{occurrence[label]}"
        cols.append((idx, key[:80]))
    return cols


# ---------------------------------------------------------------- 行规范化
def _v(value) -> str:
    """取单元格文本，占位符视为空。"""
    s = clean(value)
    if not s or s in PLACEHOLDERS:
        return ""
    return s


def _party_name(value) -> str:
    """人名/户名：去掉「(个人)/(商户)」等后缀。"""
    s = _v(value)
    if not s:
        return ""
    m = re.match(r"^(.+?)\s*[\(（]([^()（）]*)[\)）]\s*$", s)
    if m and m.group(1).strip():
        return m.group(1).strip()[:64]
    return s[:64]


def _name_from_account(value) -> str:
    """从「名字(3431751464)」这类账号写法里取名字；普通账号/openid 返回空。"""
    s = _v(value)
    if not s:
        return ""
    m = re.match(r"^(.+?)\s*[\(（]([^()（）]+)[\)）]\s*$", s)
    if not m:
        return ""
    name = m.group(1).strip()
    if not name or "@" in name:
        return ""
    return name[:64]


def _combine_time(date_val, clock_val, tx_val) -> str | None:
    """把「交易日期 + 交易时间」两列拼成一个时间戳。"""
    date_s = parse_datetime(date_val) if clean(date_val) else None
    t = parse_datetime(tx_val) if clean(tx_val) else None
    clock_s = parse_datetime(clock_val) if clean(clock_val) else None

    if date_s and date_s.startswith("1970-01-01"):
        date_s = None

    clock_part = None
    if t and not t.startswith("1970-01-01"):
        if t[11:19] != "00:00:00":
            return t
        if not date_s:
            return t
        return f"{date_s[:10]} 00:00:00"
    if t and t.startswith("1970-01-01"):
        clock_part = t[11:19]
    elif clock_s and clock_s[11:19] != "00:00:00":
        clock_part = clock_s[11:19]

    if date_s:
        return f"{date_s[:10]} {clock_part or '00:00:00'}"
    if clock_part:
        return "1970-01-01 " + clock_part
    return None


def _flag_kind(value: str) -> str | None:
    v = clean(value).lower().replace(" ", "")
    if not v:
        return None
    if v in OUT_KEYS:
        return "out"
    if v in IN_KEYS:
        return "in"
    for token in ("支出", "转出", "付款", "出账", "借"):
        if token in v:
            return "out"
    for token in ("收入", "转入", "收款", "入账", "贷"):
        if token in v:
            return "in"
    return None


def normalize_row(values, mapping: dict, profile: str = "generic",
                  extra_cols: list[tuple[int, str]] | None = None) -> tuple[dict | None, str | None]:
    if not isinstance(values, (list, tuple)):
        values = list(values)

    def raw(key):
        idx = mapping.get(key)
        if idx is None or idx < 0 or idx >= len(values):
            return None
        return values[idx]

    def txt(key) -> str:
        return _v(raw(key))

    tx = _combine_time(raw("tx_date"), raw("tx_clock"), raw("tx_time"))
    if not tx:
        return None, "交易时间无法解析"

    amount_raw = raw("amount")
    amount = parse_amount(amount_raw)
    if amount is None:
        return None, "金额无法解析"
    if abs(amount) == 0:
        return None, "金额为 0"

    flag = _flag_kind(txt("dc_flag")) or _flag_kind(txt("direction"))
    if flag is None and amount < 0:
        flag = "out"
    amount = abs(amount)

    self_acct = norm_account(txt("self_account"))
    self_name = _party_name(txt("self_name"))
    cp_acct = norm_account(txt("cp_account"))
    cp_name = _party_name(txt("cp_name"))
    cp_bank = txt("cp_bank")

    payer_raw = norm_account(txt("payer_account"))
    payer_name = _party_name(txt("payer_name"))
    payer_bank = txt("payer_bank")
    payer_card = norm_account(txt("payer_card"))
    payee_raw = norm_account(txt("payee_account"))
    payee_name = _party_name(txt("payee_name"))
    payee_bank = txt("payee_bank")
    payee_card = norm_account(txt("payee_card"))

    merchant_name = _party_name(txt("merchant_name"))
    merchant_no = txt("merchant_no")

    payer_acct, payee_acct = payer_raw, payee_raw

    if profile == "wechat":
        # ---- 微信/财付通：以「出入账标识 + 支付帐号」为准还原收付双方 ----
        if flag is None and self_acct:
            if payer_raw == self_acct and payee_raw != self_acct:
                flag = "out"
            elif payee_raw == self_acct and payer_raw != self_acct:
                flag = "in"
        if flag == "out":
            payer_acct = self_acct or payer_raw
            if payee_raw and payee_raw != self_acct:
                payee_acct = payee_raw
            elif payee_card:
                payee_acct, payee_bank = payee_card, payee_bank or ""
            elif merchant_no:
                payee_acct = merchant_no
            else:
                payee_acct = payee_raw
            if merchant_name:
                payee_name = merchant_name
            if not payer_name and self_name:
                payer_name = self_name
        elif flag == "in":
            payee_acct = self_acct or payee_raw
            if payer_raw and payer_raw != self_acct:
                payer_acct = payer_raw
            elif payer_card:
                payer_acct, payer_bank = payer_card, payer_bank or ""
            elif merchant_no:
                payer_acct = merchant_no
            else:
                payer_acct = payer_raw
            if merchant_name:
                payee_name = merchant_name
            if not payer_name:
                payer_name = _name_from_account(payer_raw) or self_name
        if not payee_name and payee_acct != self_acct:
            payee_name = merchant_name or _name_from_account(payee_raw)
    else:
        # ---- 通用 / 银行 ----
        if payer_acct or payee_acct:
            # 双边：缺的一侧尝试用本方 / 对方信息补齐
            if flag == "out":
                if not payer_acct and self_acct:
                    payer_acct, payer_name = self_acct, payer_name or self_name
                if not payee_acct and cp_acct:
                    payee_acct, payee_name, payee_bank = cp_acct, payee_name or cp_name, payee_bank or cp_bank
            elif flag == "in":
                if not payee_acct and self_acct:
                    payee_acct, payee_name = self_acct, payee_name or self_name
                if not payer_acct and cp_acct:
                    payer_acct, payer_name, payer_bank = cp_acct, payer_name or cp_name, payer_bank or cp_bank
            if self_acct:
                if payer_acct == self_acct and not payer_name:
                    payer_name = self_name
                if payee_acct == self_acct and not payee_name:
                    payee_name = self_name
        elif (self_acct or self_name) and (cp_acct or cp_name):
            # 单边：本方 + 对方 + 借贷方向
            if flag == "out":
                payer_acct, payer_name = self_acct or self_name, self_name
                payee_acct, payee_name, payee_bank = cp_acct or cp_name, cp_name, cp_bank
            elif flag == "in":
                payer_acct, payer_name, payer_bank = cp_acct or cp_name, cp_name, cp_bank
                payee_acct, payee_name = self_acct or self_name, self_name
            else:
                return None, "单边流水缺少借贷/出入账标志，无法判断收付方向"

    if not payer_acct:
        payer_acct = norm_account(payer_name)
    if not payee_acct:
        payee_acct = norm_account(payee_name)
    if not payer_acct and not payee_acct:
        return None, "缺少收付双方账号信息"
    if not payer_acct or not payee_acct:
        return None, "缺少付款方或收款方账号"
    if payer_acct == payee_acct:
        return None, "收付账号相同"

    direction = "进" if flag == "in" else ("出" if flag == "out" else "")

    extra: dict[str, str] = {}
    if extra_cols:
        for idx, key in extra_cols:
            if idx < len(values):
                value = _v(values[idx])
                if value:
                    extra[key] = value[:200]

    record = {
        "tx_time": tx,
        "serial_no": txt("serial_no")[:64],
        "order_no": txt("order_no")[:64],
        "amount": amount,
        "currency": (txt("currency") or "CNY")[:8],
        "payer_name": payer_name[:64],
        "payer_bank": payer_bank[:64],
        "payer_account": payer_acct[:64],
        "payer_card": payer_card[:32],
        "payee_name": payee_name[:64],
        "payee_bank": payee_bank[:64],
        "payee_account": payee_acct[:64],
        "payee_card": payee_card[:32],
        "summary": (txt("summary") or txt("remark"))[:300],
        "dc_flag": txt("dc_flag")[:16],
        "direction": direction,
        "channel": txt("channel")[:64],
        "payment_type": txt("payment_type")[:32],
        "trade_result": txt("trade_result")[:32],
        "merchant_name": _party_name(txt("merchant_name"))[:64],
        "merchant_no": txt("merchant_no")[:32],
        "balance": parse_amount(raw("balance")),
        "remark": txt("remark")[:300],
        "self_account": self_acct[:64],
        "self_name": self_name[:64],
        "self_bank": txt("self_bank")[:64],
        "cash_flag": txt("cash_flag")[:16],
        "source_type": profile,
        "extra_json": json.dumps(extra, ensure_ascii=False) if extra else "",
    }
    return record, None


# ---------------------------------------------------------------- 映射模板
def _signature(headers: list[str]) -> str:
    raw = "|".join(_norm_header(h) for h in headers)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


def _load_template(signature: str, profile: str) -> dict | None:
    row = db.query_one(
        "SELECT * FROM import_templates WHERE signature=? AND profile=?", (signature, profile)
    )
    if not row:
        return None
    try:
        mapping = json.loads(row["mapping_json"] or "{}")
    except json.JSONDecodeError:
        return None
    return {"id": row["id"], "name": row["name"], "mapping": mapping, "header_row": row["header_row"]}


def _save_template(signature: str, profile: str, mapping: dict, header_row: int, name: str) -> None:
    ts = db.now()
    existing = db.query_one(
        "SELECT id FROM import_templates WHERE signature=? AND profile=?", (signature, profile)
    )
    payload = json.dumps(mapping, ensure_ascii=False)
    if existing:
        db.execute(
            "UPDATE import_templates SET mapping_json=?, header_row=?, name=?, updated_at=? WHERE id=?",
            (payload, header_row, name, ts, existing["id"]),
        )
    else:
        db.execute(
            """INSERT INTO import_templates(signature, profile, name, mapping_json, header_row, created_at, updated_at)
               VALUES(?,?,?,?,?,?,?)""",
            (signature, profile, name, payload, header_row, ts, ts),
        )


def _sanitize_mapping(mapping: dict, header_count: int) -> dict[str, int]:
    out: dict[str, int] = {}
    used: set[int] = set()
    for key, value in (mapping or {}).items():
        if key not in FIELD_MAP:
            continue
        try:
            idx = int(value)
        except (TypeError, ValueError):
            continue
        if 0 <= idx < header_count and idx not in used:
            out[key] = idx
            used.add(idx)
    return out


# ---------------------------------------------------------------- 上传与解析
def _meta_path(token: str) -> Path:
    return UPLOAD_DIR / (token + ".json")


def save_upload(filename: str, data: bytes) -> dict:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    suffix = Path(filename).suffix.lower()
    if suffix not in {".xlsx", ".xlsm", ".csv", ".tsv", ".txt", ".xls"}:
        raise ApiError("仅支持 xlsx / xlsm / csv / tsv / txt 文件")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ApiError(f"文件超过 {MAX_UPLOAD_BYTES // 1024 // 1024}MB，请拆分后导入")
    token = uuid.uuid4().hex
    target = UPLOAD_DIR / (token + suffix)
    target.write_bytes(data)
    meta = {"token": token, "filename": Path(filename).name, "path": str(target), "size": len(data)}
    _meta_path(token).write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return meta


def _load_meta(token: str) -> dict:
    if not token:
        raise ApiError("缺少上传令牌（token）")
    p = _meta_path(str(token))
    if not p.is_file():
        raise ApiError("上传记录已过期，请重新选择文件", 404)
    return json.loads(p.read_text(encoding="utf-8"))


@route("POST", r"/api/import/upload")
def upload(ctx):
    filename = (ctx.arg("filename") or "upload.xlsx").strip()
    data = ctx.body
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise ApiError("没有收到文件内容")
    meta = save_upload(filename, bytes(data))
    meta.pop("path", None)
    return meta


def _missing_reason(mapping: dict, profile: str) -> str | None:
    if "amount" not in mapping:
        return "未识别到金额列，请手动指定"
    if "tx_time" not in mapping and "tx_date" not in mapping:
        return "未识别到交易时间列，请手动指定"
    if not any(k in mapping for k in SIDE_KEYS):
        return "未识别到收付双方账号列，请手动指定"
    if not any(k in mapping for k in ("payer_account", "payee_account")):
        if profile == "wechat":
            if "self_account" not in mapping:
                return "未识别到本方支付帐号列，请手动指定"
        elif not ({"self_account"} & set(mapping)) or not ({"cp_account"} & set(mapping)):
            if not ({"dc_flag", "direction"} & set(mapping)):
                return "单边流水缺少借贷/出入账标志列，请手动指定"
            return "未识别到本方或对方账号列，请手动指定"
    return None


def _quality_precheck(rows: list, mapping: dict, profile: str, extra_cols) -> dict:
    """导入前质量预检：可解析性、异常原因、重复、掩码账号、时间范围等。"""
    q = {
        "scanned": len(rows), "valid": 0, "invalid": 0,
        "invalid_time": 0, "invalid_amount": 0, "zero_amount": 0,
        "same_account": 0, "missing_side": 0, "missing_flag": 0,
        "masked_accounts": 0, "duplicate_rows": 0, "serial_conflict": 0,
        "direction_in": 0, "direction_out": 0, "direction_unknown": 0,
        "time_start": None, "time_end": None,
    }
    seen: set[tuple] = set()
    serial_amounts: dict[str, set] = {}
    for row in rows:
        record, err = normalize_row(list(row), mapping, profile, extra_cols)
        if err:
            q["invalid"] += 1
            if err.startswith("交易时间"):
                q["invalid_time"] += 1
            elif err == "金额无法解析":
                q["invalid_amount"] += 1
            elif err == "金额为 0":
                q["zero_amount"] += 1
            elif "相同" in err:
                q["same_account"] += 1
            elif "标志" in err:
                q["missing_flag"] += 1
            else:
                q["missing_side"] += 1
            continue
        q["valid"] += 1
        keys = _dedupe_keys(record)
        if any(k in seen for k in keys):
            q["duplicate_rows"] += 1
        seen.update(keys)
        if record["serial_no"]:
            serial_amounts.setdefault(record["serial_no"], set()).add(round(record["amount"], 2))
        if "*" in (record["payer_account"] or "") or "*" in (record["payee_account"] or ""):
            q["masked_accounts"] += 1
        direction = record["direction"]
        if direction == "进":
            q["direction_in"] += 1
        elif direction == "出":
            q["direction_out"] += 1
        else:
            q["direction_unknown"] += 1
        t = record["tx_time"]
        if not q["time_start"] or t < q["time_start"]:
            q["time_start"] = t
        if not q["time_end"] or t > q["time_end"]:
            q["time_end"] = t
    q["serial_conflict"] = sum(1 for amounts in serial_amounts.values() if len(amounts) > 1)
    return q


def _quality_warnings(q: dict) -> list[str]:
    notes = []
    if q.get("invalid"):
        parts = []
        for key, label in (("invalid_time", "时间"), ("invalid_amount", "金额无法解析"),
                           ("zero_amount", "金额为0"), ("same_account", "收付账号相同"),
                           ("missing_flag", "缺少方向"), ("missing_side", "缺少收付方")):
            if q.get(key):
                parts.append(f"{label} {q[key]}")
        notes.append(f"预检：{q['invalid']} 行无法解析（{'，'.join(parts)}），导入时将跳过")
    if q.get("duplicate_rows"):
        notes.append(f"预检：发现 {q['duplicate_rows']} 行重复（同一流水号/订单号或收付账号+金额+时间）")
    if q.get("masked_accounts"):
        notes.append(f"预检：{q['masked_accounts']} 行账号为掩码（含 *），分析关联时可能无法匹配")
    if q.get("serial_conflict"):
        notes.append(f"预检：{q['serial_conflict']} 个流水号对应多笔不同金额，请人工核对")
    return notes


def preview_sheet(meta: dict, sheet: str | None = None) -> dict:
    path = Path(meta["path"])
    summaries = _sheet_summaries(path)
    names = [s["name"] for s in summaries]
    chosen = sheet if sheet in names else None
    if chosen is None:
        chosen = next((s["name"] for s in summaries if s.get("has_data")), names[0] if names else None)
    sheet_has_data = next((bool(s.get("has_data")) for s in summaries if s["name"] == chosen), None)

    src = TableSource(path, chosen)
    rows = _read_rows(src, SCAN_ROWS + 1)
    if not rows:
        return {
            "token": meta["token"], "filename": meta["filename"], "sheets": names,
            "sheet_summaries": summaries, "sheet": chosen, "header_row": 1,
            "headers": [], "sample": [], "mapping": {}, "format": "unknown", "profile": "generic",
            "profile_label": PROFILE_LABELS["generic"], "has_data": False, "data_rows": 0,
            "row_count_estimate": 0, "fields": _fields_payload(), "warnings": ["文件内容为空"],
            "extra_columns": [], "template_applied": False, "template_name": "",
            "quality": {"scanned": 0, "valid": 0, "invalid": 0},
        }

    header_idx = _detect_header(rows)
    headers = [clean(c) for c in rows[header_idx]]
    while headers and not headers[-1]:
        headers.pop()
    if not headers:
        raise ApiError("未能识别表头")

    data_rows = [r for r in rows[header_idx + 1:] if any(clean(c) for c in r)]
    profile = detect_profile(headers)
    auto_mapping = suggest_mapping(headers)
    signature = _signature(headers)
    mapping = dict(auto_mapping)
    template_applied = False
    template_name = ""
    tpl = _load_template(signature, profile)
    if tpl:
        tm = _sanitize_mapping(tpl["mapping"], len(headers))
        # 模板只在至少解决了必填字段时覆盖自动映射
        if tm and ("amount" in tm) and ("tx_time" in tm or "tx_date" in tm):
            mapping = tm
            template_applied = True
            template_name = tpl.get("name") or ""

    warnings: list[str] = []
    if not data_rows:
        warnings.append("该工作表只有表头或内容为空，未发现可导入的数据行")
    if len(mapping) < 3:
        warnings.append("未能可靠识别表头：请确认表头所在行，或在「映射设置」中手动指定字段")
    missing = _missing_reason(mapping, profile)
    if missing:
        warnings.append(missing)
    if profile == "generic" and not any(k in mapping for k in ("dc_flag", "direction")) \
            and not ("payer_account" in mapping and "payee_account" in mapping):
        warnings.append("未识别到借贷/出入账标志列，单边流水可能无法判断收付方向")
    extra_cols = _extra_columns(headers, mapping)
    if extra_cols:
        warnings.append(f"有 {len(extra_cols)} 列未映射，将原样保存在流水的扩展字段中（不丢失）")

    sample = []
    for row in data_rows[:MAX_PREVIEW_ROWS]:
        record, err = normalize_row(list(row), mapping, profile, extra_cols)
        sample.append({
            "cells": [clean(c)[:60] for c in row[: len(headers)]],
            "ok": err is None,
            "reason": err or "",
        })

    quality = _quality_precheck(data_rows, mapping, profile, extra_cols)
    warnings.extend(_quality_warnings(quality))

    if sheet_has_data is None:
        sheet_has_data = bool(data_rows)

    return {
        "token": meta["token"],
        "filename": meta["filename"],
        "sheets": names,
        "sheet_summaries": summaries,
        "sheet": chosen,
        "header_row": header_idx + 1,
        "headers": headers,
        "sample": sample,
        "mapping": mapping,
        "format": describe_format(mapping),
        "profile": profile,
        "profile_label": PROFILE_LABELS[profile],
        "has_data": bool(data_rows),
        "data_rows": len(data_rows),
        "data_rows_capped": len(rows) >= SCAN_ROWS + 1,
        "row_count_estimate": len(data_rows),
        "fields": _fields_payload(),
        "warnings": warnings,
        "extra_columns": [key for _, key in extra_cols],
        "template_applied": template_applied,
        "template_name": template_name,
        "sheet_has_data": sheet_has_data,
        "quality": quality,
    }


def _fields_payload() -> list[dict]:
    return [
        {"key": f["key"], "label": f["label"], "required": f["required"], "aliases": f["aliases"][:6]}
        for f in FIELD_DEFS
    ]


@route("GET", r"/api/import/samples")
def list_samples(ctx):
    items = []
    if SAMPLES_DIR.is_dir():
        for p in sorted(SAMPLES_DIR.glob("*")):
            if p.suffix.lower() in {".xlsx", ".xlsm", ".csv", ".tsv", ".txt"}:
                items.append({"name": p.name, "size": p.stat().st_size})
    return {"items": items}


@route("POST", r"/api/import/sample-load")
def load_sample(ctx):
    body = ctx.json_body()
    name = Path(str(body.get("name") or "")).name
    target = SAMPLES_DIR / name
    if not target.is_file():
        raise ApiError("示例文件不存在", 404)
    meta = save_upload(name, target.read_bytes())
    meta.pop("path", None)
    return meta


@route("POST", r"/api/import/preview")
def preview(ctx):
    body = ctx.json_body()
    meta = _load_meta(body.get("token"))
    return preview_sheet(meta, body.get("sheet"))


# ---------------------------------------------------------------- 入库
def _dedupe_keys(record: dict) -> list[tuple]:
    keys: list[tuple] = []
    if record.get("serial_no"):
        keys.append(("S", record["serial_no"], round(record["amount"], 2), record["tx_time"]))
    if record.get("order_no"):
        keys.append(("O", record["order_no"], round(record["amount"], 2), record["tx_time"]))
    keys.append((
        "F", record.get("payer_account") or record.get("payer_name") or "",
        record.get("payee_account") or record.get("payee_name") or "",
        round(record["amount"], 2), record["tx_time"],
    ))
    return keys


def _load_existing_keys(case_id: int) -> set[tuple]:
    keys: set[tuple] = set()
    for r in db.query(
        """SELECT serial_no, order_no, amount, tx_time, payer_account, payee_account,
                  payer_name, payee_name FROM flows WHERE case_id=?""",
        (case_id,),
    ):
        rec = {
            "serial_no": r["serial_no"] or "",
            "order_no": r["order_no"] or "",
            "amount": r["amount"] or 0,
            "tx_time": r["tx_time"] or "",
            "payer_account": r["payer_account"] or "",
            "payee_account": r["payee_account"] or "",
            "payer_name": r["payer_name"] or "",
            "payee_name": r["payee_name"] or "",
        }
        keys.update(_dedupe_keys(rec))
    return keys


INSERT_SQL = """INSERT INTO flows(
    case_id, batch_id, tx_time, serial_no, order_no, amount, currency,
    payer_name, payer_bank, payer_account, payer_card, payee_name, payee_bank, payee_account, payee_card,
    summary, dc_flag, direction, channel, payment_type, trade_result, merchant_name,
    merchant_no, balance, remark, self_account, self_name, self_bank, cash_flag, source_type, extra_json)
    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"""


def _record_row(case_id: int, batch_id: int, record: dict) -> tuple:
    return (
        case_id, batch_id, record["tx_time"], record["serial_no"], record["order_no"],
        record["amount"], record["currency"], record["payer_name"], record["payer_bank"],
        record["payer_account"], record["payer_card"], record["payee_name"], record["payee_bank"],
        record["payee_account"], record["payee_card"], record["summary"], record["dc_flag"],
        record["direction"], record["channel"], record["payment_type"], record["trade_result"],
        record["merchant_name"], record["merchant_no"], record["balance"], record["remark"],
        record["self_account"], record["self_name"], record["self_bank"], record["cash_flag"],
        record["source_type"], record["extra_json"],
    )


def _choose_sheets(meta: dict, entry: dict) -> list[str]:
    path = Path(meta["path"])
    src = TableSource(path)
    all_names = src.sheet_names()
    requested = entry.get("sheets")
    if isinstance(requested, list) and requested:
        picked = [s for s in requested if s in all_names]
        if picked:
            return picked
    sheet = entry.get("sheet")
    if sheet and sheet in all_names:
        return [sheet]
    summaries = _sheet_summaries(path)
    with_data = [s["name"] for s in summaries if s.get("has_data")]
    return with_data[:1] or all_names[:1]


def _commit_file(case_id: int, entry: dict, default_dedupe: bool = True) -> dict:
    meta = _load_meta(entry.get("token"))
    path = Path(meta["path"])
    filename = meta["filename"]
    sheets = _choose_sheets(meta, entry)
    dedupe = bool(entry.get("dedupe", default_dedupe))
    profile = entry.get("profile") or "generic"
    mapping = _sanitize_mapping(entry.get("mapping") or {}, 10**6) if entry.get("mapping") else {}
    header_row = entry.get("header_row")

    batch_id = db.execute(
        """INSERT INTO import_batches(case_id, filename, sheet_name, total_rows, imported_rows,
             failed_rows, skipped_rows, duplicate_rows, source_type, status, mapping_json, created_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
        (case_id, filename, ",".join(sheets), 0, 0, 0, 0, 0, profile, "importing",
         json.dumps(mapping, ensure_ascii=False), db.now()),
    )

    existing_keys = _load_existing_keys(case_id) if dedupe else set()
    seen_keys: set[tuple] = set()
    total = imported = failed = skipped = duplicates = 0
    errors: list[dict] = []
    quality = {
        "scanned": 0, "valid": 0, "invalid": 0, "duplicate_rows": 0, "skipped": 0,
        "invalid_time": 0, "invalid_amount": 0, "zero_amount": 0, "same_account": 0,
        "missing_side": 0, "missing_flag": 0, "masked_accounts": 0,
        "direction_in": 0, "direction_out": 0, "direction_unknown": 0,
        "time_start": None, "time_end": None,
    }
    conn = db.connect()
    buffer: list[tuple] = []
    first_headers: list[str] = []
    first_mapping = mapping
    first_profile = profile
    first_header_row = 0

    try:
        with conn:
            for sheet_index, sheet in enumerate(sheets):
                src = TableSource(path, sheet)
                iterator = src.rows()
                head: list[tuple] = []
                for _ in range(20):
                    try:
                        head.append(next(iterator))
                    except StopIteration:
                        break
                if not head:
                    continue

                if header_row and sheet_index == 0:
                    header_index = max(0, int(header_row) - 1)
                else:
                    header_index = _detect_header(head)
                headers = [clean(c) for c in head[header_index]]
                while headers and not headers[-1]:
                    headers.pop()
                if not headers:
                    continue

                sheet_profile = detect_profile(headers) if not entry.get("profile") else profile
                if mapping and sheet_index == 0:
                    sheet_mapping = _sanitize_mapping(mapping, len(headers))
                else:
                    sheet_mapping = _sanitize_mapping(suggest_mapping(headers), len(headers))
                extra_cols = _extra_columns(headers, sheet_mapping)
                if sheet_index == 0:
                    first_headers = headers
                    first_mapping = sheet_mapping
                    first_profile = sheet_profile
                    first_header_row = header_index + 1

                row_no = header_index + 1  # 1-based excel row of header

                def process(row: tuple) -> None:
                    nonlocal total, imported, failed, skipped, duplicates, row_no
                    row_no += 1
                    total += 1
                    if not any(clean(c) for c in row):
                        skipped += 1
                        quality["skipped"] += 1
                        return
                    quality["scanned"] += 1
                    record, err = normalize_row(list(row), sheet_mapping, sheet_profile, extra_cols)
                    if err:
                        failed += 1
                        quality["invalid"] += 1
                        if err.startswith("交易时间"):
                            quality["invalid_time"] += 1
                        elif err == "金额无法解析":
                            quality["invalid_amount"] += 1
                        elif err == "金额为 0":
                            quality["zero_amount"] += 1
                        elif "相同" in err:
                            quality["same_account"] += 1
                        elif "标志" in err:
                            quality["missing_flag"] += 1
                        else:
                            quality["missing_side"] += 1
                        if len(errors) < 50:
                            errors.append({
                                "sheet": sheet, "row": row_no, "reason": err,
                                "cells": [clean(c)[:30] for c in row[:8]],
                            })
                        return
                    keys = _dedupe_keys(record)
                    if dedupe and any(k in existing_keys or k in seen_keys for k in keys):
                        duplicates += 1
                        quality["duplicate_rows"] += 1
                        return
                    seen_keys.update(keys)
                    buffer.append(_record_row(case_id, batch_id, record))
                    imported += 1
                    quality["valid"] += 1
                    if "*" in (record["payer_account"] or "") or "*" in (record["payee_account"] or ""):
                        quality["masked_accounts"] += 1
                    if record["direction"] == "进":
                        quality["direction_in"] += 1
                    elif record["direction"] == "出":
                        quality["direction_out"] += 1
                    else:
                        quality["direction_unknown"] += 1
                    t = record["tx_time"]
                    if not quality["time_start"] or t < quality["time_start"]:
                        quality["time_start"] = t
                    if not quality["time_end"] or t > quality["time_end"]:
                        quality["time_end"] = t
                    if len(buffer) >= INSERT_CHUNK:
                        conn.executemany(INSERT_SQL, buffer)
                        buffer.clear()

                for row in head[header_index + 1:]:
                    process(row)
                for row in iterator:
                    process(row)
            if buffer:
                conn.executemany(INSERT_SQL, buffer)
                buffer.clear()
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        db.execute(
            """UPDATE import_batches SET status='failed', total_rows=?, imported_rows=?,
                   failed_rows=?, skipped_rows=?, duplicate_rows=?, errors_json=? WHERE id=?""",
            (total, imported, failed, skipped, duplicates,
             json.dumps(errors + [{"reason": str(exc)}], ensure_ascii=False), batch_id),
        )
        raise ApiError(f"导入失败：{exc}", 500)

    data_rows = total - skipped
    if data_rows == 0:
        status = "empty"
    elif imported == 0 and failed > 0:
        status = "failed"
    elif failed > 0:
        status = "partial"
    else:
        status = "done"

    period_start = quality["time_start"][:10] if quality["time_start"] else ""
    period_end = quality["time_end"][:10] if quality["time_end"] else ""
    db.execute(
        """UPDATE import_batches SET total_rows=?, imported_rows=?, failed_rows=?, skipped_rows=?,
             duplicate_rows=?, status=?, source_type=?, mapping_json=?, errors_json=?, quality_json=?,
             period_start=COALESCE(NULLIF(period_start,''), ?),
             period_end=COALESCE(NULLIF(period_end,''), ?)
           WHERE id=?""",
        (total, imported, failed, skipped, duplicates, status, first_profile,
         json.dumps(first_mapping, ensure_ascii=False), json.dumps(errors, ensure_ascii=False),
         json.dumps(quality, ensure_ascii=False), period_start, period_end, batch_id),
    )
    try:
        from services import cases as cases_mod
        cases_mod.log(case_id, "导入流水",
                      f"{filename}：成功 {imported} 笔，失败 {failed}，重复 {duplicates}，跳过 {skipped}")
    except Exception:  # noqa: BLE001
        traceback.print_exc()

    if first_headers:
        try:
            _save_template(_signature(first_headers), first_profile, first_mapping,
                           first_header_row or 1, filename)
        except Exception:  # noqa: BLE001
            traceback.print_exc()

    return {
        "token": meta["token"],
        "filename": filename,
        "sheets": sheets,
        "batch_id": batch_id,
        "total": total,
        "imported": imported,
        "failed": failed,
        "skipped": skipped,
        "duplicates": duplicates,
        "status": status,
        "errors": errors,
        "format": describe_format(first_mapping),
        "profile": first_profile,
        "quality": quality,
    }


def resolve_missing_names(case_id: int) -> int:
    """用同案其它流水补齐空白的收付款人名称（如微信流水本方户名只在入账行出现）。"""
    rows = db.query(
        """SELECT account, name, COUNT(*) AS c FROM (
             SELECT payer_account AS account, payer_name AS name FROM flows
               WHERE case_id=? AND payer_account<>'' AND payer_name<>''
             UNION ALL
             SELECT payee_account, payee_name FROM flows
               WHERE case_id=? AND payee_account<>'' AND payee_name<>''
             UNION ALL
             SELECT self_account, self_name FROM flows
               WHERE case_id=? AND self_account<>'' AND self_name<>''
           ) GROUP BY account, name ORDER BY c DESC""",
        (case_id, case_id, case_id),
    )
    best: dict[str, str] = {}
    for r in rows:
        best.setdefault(r["account"], r["name"])
    updated = 0
    for account, name in best.items():
        cur = db.connect().execute(
            "UPDATE flows SET payer_name=? WHERE case_id=? AND payer_account=? AND COALESCE(payer_name,'')=''",
            (name, case_id, account),
        )
        updated += cur.rowcount
        cur = db.connect().execute(
            "UPDATE flows SET payee_name=? WHERE case_id=? AND payee_account=? AND COALESCE(payee_name,'')=''",
            (name, case_id, account),
        )
        updated += cur.rowcount
        cur = db.connect().execute(
            "UPDATE flows SET self_name=? WHERE case_id=? AND self_account=? AND COALESCE(self_name,'')=''",
            (name, case_id, account),
        )
        updated += cur.rowcount
    db.connect().commit()
    return updated


@route("POST", r"/api/import/commit")
def commit(ctx):
    body = ctx.json_body()
    case_id = int(body.get("case_id") or 0)
    case = db.query_one("SELECT * FROM cases WHERE id = ?", (case_id,))
    if not case:
        raise ApiError("案件不存在", 404)

    files = body.get("files")
    single = not isinstance(files, list) or not files
    if single:
        files = [body]
    default_dedupe = bool(body.get("dedupe", True))

    results: list[dict] = []
    for entry in files:
        if not isinstance(entry, dict):
            continue
        try:
            results.append(_commit_file(case_id, entry, default_dedupe))
        except ApiError as exc:
            results.append({
                "token": entry.get("token"), "filename": "",
                "status": "failed", "error": exc.message,
                "total": 0, "imported": 0, "failed": 0, "skipped": 0, "duplicates": 0,
            })
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            results.append({
                "token": entry.get("token"), "filename": "",
                "status": "failed", "error": str(exc),
                "total": 0, "imported": 0, "failed": 0, "skipped": 0, "duplicates": 0,
            })

    resolve_missing_names(case_id)
    db.execute("UPDATE cases SET status='analyzing', updated_at=? WHERE id=?", (db.now(), case_id))

    summary = {
        "files": len(results),
        "imported": sum(r.get("imported", 0) for r in results),
        "failed": sum(r.get("failed", 0) for r in results),
        "skipped": sum(r.get("skipped", 0) for r in results),
        "duplicates": sum(r.get("duplicates", 0) for r in results),
        "status": "done" if all(r.get("status") in ("done", "empty") for r in results) else "partial",
    }
    out: dict = {"results": results, "summary": summary}
    if single and results:
        r = results[0]
        out.update({
            "batch_id": r.get("batch_id"), "total": r.get("total", 0),
            "imported": r.get("imported", 0), "failed": r.get("failed", 0),
            "skipped": r.get("skipped", 0), "duplicates": r.get("duplicates", 0),
            "status": r.get("status"), "errors": r.get("errors", []),
            "format": r.get("format"), "profile": r.get("profile"), "error": r.get("error"),
            "quality": r.get("quality"),
        })
    return out


@route("GET", r"/api/import/batches")
def batches(ctx):
    case_id = ctx.arg_int("case_id")
    rows = db.query(
        """SELECT b.*, (SELECT COUNT(*) FROM flows f WHERE f.batch_id=b.id) AS flow_count
           FROM import_batches b WHERE b.case_id=? ORDER BY b.id DESC LIMIT 100""",
        (case_id,),
    )
    items = []
    for r in rows:
        item = dict(r)
        item["mapping"] = json.loads(item.pop("mapping_json") or "{}")
        item["errors"] = json.loads(item.pop("errors_json") or "[]")
        try:
            item["quality"] = json.loads(item.pop("quality_json") or "null")
        except json.JSONDecodeError:
            item["quality"] = None
        items.append(item)
    return {"items": items}


@route("PATCH", r"/api/import/batches/(?P<batch_id>\d+)")
def update_batch(ctx):
    """编辑批次调证档案（来源机构、被调主体、调证文号、覆盖期间等）。"""
    batch_id = int(ctx.params["batch_id"])
    row = db.query_one("SELECT * FROM import_batches WHERE id=?", (batch_id,))
    if not row:
        raise ApiError("批次不存在", 404)
    body = ctx.json_body()
    fields, params = [], []
    labels = []
    for key, label, limit in (
        ("filename", "文件名", 200), ("source_org", "来源机构", 100), ("subject", "被调主体", 100),
        ("cert_no", "调证文号", 100), ("cert_date", "调证日期", 30), ("period_start", "起始日期", 20),
        ("period_end", "截止日期", 20), ("completeness", "完整性", 20), ("note", "备注", 300),
    ):
        if key in body:
            fields.append(f"{key} = ?")
            params.append(str(body[key] or "").strip()[:limit])
            labels.append(label)
    if not fields:
        raise ApiError("没有需要更新的字段")
    params.append(batch_id)
    db.execute(f"UPDATE import_batches SET {', '.join(fields)} WHERE id = ?", tuple(params))
    try:
        from services import cases as cases_mod
        cases_mod.log(row["case_id"], "编辑批次调证信息",
                      f"{row['filename']}：" + "、".join(labels))
    except Exception:  # noqa: BLE001
        traceback.print_exc()
    updated = db.query_one("SELECT * FROM import_batches WHERE id=?", (batch_id,))
    item = dict(updated)
    try:
        item["quality"] = json.loads(item.pop("quality_json") or "null")
    except json.JSONDecodeError:
        item["quality"] = None
    item.pop("mapping_json", None)
    item.pop("errors_json", None)
    return {"item": item}


@route("DELETE", r"/api/import/batches/(?P<batch_id>\d+)")
def delete_batch(ctx):
    batch_id = int(ctx.params["batch_id"])
    row = db.query_one("SELECT * FROM import_batches WHERE id=?", (batch_id,))
    if not row:
        raise ApiError("批次不存在", 404)
    db.execute("DELETE FROM flows WHERE batch_id=?", (batch_id,))
    db.execute("DELETE FROM import_batches WHERE id=?", (batch_id,))
    try:
        from services import cases as cases_mod
        cases_mod.log(row["case_id"], "删除导入批次", row["filename"])
    except Exception:  # noqa: BLE001
        traceback.print_exc()
    return {"ok": True}
