-- 资金分析系统 · 数据库结构
-- SQLite 3 / UTF-8

PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;

-- 案件
CREATE TABLE IF NOT EXISTS cases (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    case_no       TEXT    NOT NULL UNIQUE,
    name          TEXT    NOT NULL,
    case_type     TEXT    NOT NULL DEFAULT '刑侦',
    region        TEXT,
    handler       TEXT,
    status        TEXT    NOT NULL DEFAULT 'analyzing', -- analyzing | done | archived
    remark        TEXT,
    source        TEXT,                          -- 案件来源：报案 / 移送 / 自侦 等
    filed_at      TEXT,                          -- 立案时间
    co_handler    TEXT,                          -- 协办人 / 专案组
    stage         TEXT,                          -- 案件阶段
    created_at    TEXT    NOT NULL,
    updated_at    TEXT    NOT NULL
);

-- 导入批次
CREATE TABLE IF NOT EXISTS import_batches (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id       INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    filename      TEXT    NOT NULL,
    sheet_name    TEXT,
    total_rows    INTEGER NOT NULL DEFAULT 0,
    imported_rows INTEGER NOT NULL DEFAULT 0,
    failed_rows   INTEGER NOT NULL DEFAULT 0,
    skipped_rows  INTEGER NOT NULL DEFAULT 0,   -- 空行 / 无有效数据行
    duplicate_rows INTEGER NOT NULL DEFAULT 0,  -- 去重跳过
    source_type   TEXT,                          -- wechat | bank | generic
    status        TEXT    NOT NULL DEFAULT 'done', -- done | partial | empty | failed
    mapping_json  TEXT,
    errors_json   TEXT,
    quality_json  TEXT,                          -- 导入质量统计
    source_org    TEXT,                          -- 调证来源机构（银行 / 支付机构）
    subject       TEXT,                          -- 被调主体（人 / 单位）
    cert_no       TEXT,                          -- 调证文号
    cert_date     TEXT,                          -- 调证日期
    period_start  TEXT,                          -- 数据覆盖起始
    period_end    TEXT,                          -- 数据覆盖截止
    completeness  TEXT,                          -- 完整 / 部分 / 待确认
    note          TEXT,                          -- 批次备注
    created_at    TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_batch_case ON import_batches(case_id, id DESC);

-- 资金流水
CREATE TABLE IF NOT EXISTS flows (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id        INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    batch_id       INTEGER REFERENCES import_batches(id) ON DELETE SET NULL,
    tx_time        TEXT    NOT NULL,             -- ISO: YYYY-MM-DD HH:MM:SS
    serial_no      TEXT,                          -- 交易流水号
    order_no       TEXT,                          -- 支付订单号 / 交易订单号
    amount         REAL    NOT NULL DEFAULT 0,
    currency       TEXT    NOT NULL DEFAULT 'CNY',
    payer_name     TEXT,
    payer_bank     TEXT,
    payer_account  TEXT,
    payer_card     TEXT,                          -- 付款方银行卡号（微信/第三方常与支付帐号并存）
    payee_name     TEXT,
    payee_bank     TEXT,
    payee_account  TEXT,
    payee_card     TEXT,                          -- 收款方银行卡号
    summary        TEXT,                          -- 业务标注 / 摘要 / 用途
    dc_flag        TEXT,                          -- 借 / 贷
    direction      TEXT,                          -- 进 / 出（相对主账号）
    channel        TEXT,                          -- 交易类型 / 渠道
    payment_type   TEXT,                          -- 支付类型（快捷交易等）
    trade_result   TEXT,                          -- 交易结果
    merchant_name  TEXT,
    merchant_no    TEXT,
    balance        REAL,                          -- 交易后余额
    remark         TEXT,
    self_account   TEXT,                          -- 查询/本方账号（第三方流水自带）
    self_name      TEXT,
    self_bank      TEXT,                          -- 查询/本方开户行
    cash_flag      TEXT,                          -- 现金标志
    source_type    TEXT,                          -- wechat | bank | generic
    extra_json     TEXT,                          -- 未映射列的原始值（JSON）
    flag           TEXT,                          -- 办案标记：suspicious/verified/key 等
    note           TEXT,                          -- 办案备注
    excluded       INTEGER NOT NULL DEFAULT 0     -- 1 = 排除分析（不参与统计与算法，仍保留）
);

CREATE INDEX IF NOT EXISTS idx_flow_case_time   ON flows(case_id, tx_time);
CREATE INDEX IF NOT EXISTS idx_flow_payer       ON flows(case_id, payer_account);
CREATE INDEX IF NOT EXISTS idx_flow_payee       ON flows(case_id, payee_account);
CREATE INDEX IF NOT EXISTS idx_flow_payer_name  ON flows(case_id, payer_name);
CREATE INDEX IF NOT EXISTS idx_flow_payee_name  ON flows(case_id, payee_name);
CREATE INDEX IF NOT EXISTS idx_flow_amount      ON flows(case_id, amount);
-- 注意：serial_no / order_no 上的索引在 db._migrate() 中创建（旧库需要先 ALTER 加列）

-- 导入模板：同一表头结构下次自动套用列映射
CREATE TABLE IF NOT EXISTS import_templates (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    signature     TEXT    NOT NULL,               -- 表头指纹（归一化后）
    profile       TEXT    NOT NULL DEFAULT 'generic',
    name          TEXT,
    mapping_json  TEXT    NOT NULL,
    header_row    INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT    NOT NULL,
    updated_at    TEXT    NOT NULL,
    UNIQUE(signature, profile)
);

-- 分析报告
CREATE TABLE IF NOT EXISTS reports (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id       INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    kind          TEXT    NOT NULL,               -- case | trace | backflow | bridge | frequency | cluster | cashmatch
    title         TEXT    NOT NULL,
    subject       TEXT,
    summary       TEXT,
    content_json  TEXT    NOT NULL,               -- 报告结构化内容（章节/指标/表格）
    created_at    TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_report_case ON reports(case_id, id DESC);

-- 键值设置
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);

-- 涉案主体：人 / 单位
CREATE TABLE IF NOT EXISTS subjects (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id       INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    name          TEXT    NOT NULL,
    kind          TEXT    NOT NULL DEFAULT 'person',   -- person | company
    role          TEXT    NOT NULL DEFAULT 'other',    -- suspect | victim | middle | merchant | witness | whitelist | other
    id_no         TEXT,
    phone         TEXT,
    remark        TEXT,
    created_at    TEXT    NOT NULL,
    updated_at    TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_subject_case ON subjects(case_id);

-- 主体关联账户：一人多卡 / 微信 / 支付宝等
CREATE TABLE IF NOT EXISTS subject_accounts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id       INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    subject_id    INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    account       TEXT    NOT NULL,
    channel       TEXT    NOT NULL DEFAULT 'bank',     -- bank | wechat | alipay | other
    bank          TEXT,
    label         TEXT,
    note          TEXT,
    created_at    TEXT    NOT NULL,
    UNIQUE(case_id, account)
);
CREATE INDEX IF NOT EXISTS idx_subject_acc_case ON subject_accounts(case_id, account);
CREATE INDEX IF NOT EXISTS idx_subject_acc_subject ON subject_accounts(subject_id);

-- 案件操作日志
CREATE TABLE IF NOT EXISTS case_logs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id       INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    action        TEXT    NOT NULL,
    detail        TEXT,
    actor         TEXT,
    created_at    TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_case_log ON case_logs(case_id, id DESC);

-- 辅助数据导入记录（电商店铺/订单、登录日志等非流水数据）
CREATE TABLE IF NOT EXISTS aux_batches (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id       INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    kind          TEXT    NOT NULL,                -- ecommerce_shop | ecommerce_trade | login
    filename      TEXT    NOT NULL,
    total_rows    INTEGER NOT NULL DEFAULT 0,
    imported_rows INTEGER NOT NULL DEFAULT 0,
    skipped_rows  INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_aux_batch_case ON aux_batches(case_id, id DESC);

-- 电商店铺（电商交叉分析）
CREATE TABLE IF NOT EXISTS ecommerce_shops (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id       INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    platform      TEXT,                            -- taobao / xianyu / 抖店 等
    shop_account  TEXT,                            -- 店铺账号
    shop_name     TEXT,                            -- 店铺名称
    owner_type    TEXT,                            -- person | enterprise
    owner_name    TEXT,                            -- 店主 / 企业名
    owner_id_card TEXT,                            -- 店主身份证
    owner_uscc    TEXT,                            -- 企业统一社会信用代码
    owner_anchor  TEXT,                            -- 归组锚点键（身份证/统一码/店铺）
    zfbid         TEXT,                            -- 支付宝用户ID（收款绑定）
    shop_complete TEXT,                            -- 裸店/空壳 / 待完善 / 完整
    brand_like    INTEGER NOT NULL DEFAULT 0,      -- 店招仿品牌但主体为个人
    source_file   TEXT,
    extra_json    TEXT,
    created_at    TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_eshop_case ON ecommerce_shops(case_id);
CREATE INDEX IF NOT EXISTS idx_eshop_anchor ON ecommerce_shops(case_id, owner_anchor);

-- 电商订单 / 交易事实（电商交叉分析）
CREATE TABLE IF NOT EXISTS ecommerce_trades (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id       INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    platform      TEXT,
    order_no      TEXT,
    shop_account  TEXT,
    shop_name     TEXT,
    owner_name    TEXT,
    owner_anchor  TEXT,
    buyer_account TEXT,                            -- 买家账号
    buyer_name    TEXT,                            -- 买家（下单人）
    payer_zfbid   TEXT,                            -- 付款支付宝ID
    payer_name    TEXT,                            -- 实际付款人
    product_name  TEXT,
    amount        REAL    NOT NULL DEFAULT 0,
    trade_time    TEXT,
    status        TEXT,
    receiver_name TEXT,                            -- 收货人
    receiver_phone TEXT,                           -- 收货电话
    receiver_phone_key TEXT,                       -- 收货电话归一化键
    ship_address  TEXT,                            -- 收货地址
    ship_addr_key TEXT,                            -- 收货地址归一化键
    fund_flow_id  INTEGER,                         -- 关联 case_fund_flow.id（若有）
    source_file   TEXT,
    extra_json    TEXT,
    created_at    TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_etrade_case ON ecommerce_trades(case_id);
CREATE INDEX IF NOT EXISTS idx_etrade_shop ON ecommerce_trades(case_id, shop_account);
CREATE INDEX IF NOT EXISTS idx_etrade_order ON ecommerce_trades(case_id, order_no);
CREATE INDEX IF NOT EXISTS idx_etrade_phone ON ecommerce_trades(case_id, receiver_phone_key);
CREATE INDEX IF NOT EXISTS idx_etrade_addr ON ecommerce_trades(case_id, ship_addr_key);

-- 账户登录日志（账户登录分析）
CREATE TABLE IF NOT EXISTS login_logs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id       INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    login_account TEXT,                            -- 登录账号
    platform      TEXT,                            -- alipay / taobao / wechat / xianyu
    zfb_user_id   TEXT,                            -- 支付宝用户ID
    account_name  TEXT,                            -- 账户名
    ip            TEXT,                            -- 客户端IP
    login_time    TEXT,                            -- 登录时间
    device        TEXT,
    location      TEXT,
    source_file   TEXT,
    extra_json    TEXT,
    created_at    TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_login_case_time ON login_logs(case_id, login_time);
CREATE INDEX IF NOT EXISTS idx_login_case_ip ON login_logs(case_id, ip);
CREATE INDEX IF NOT EXISTS idx_login_case_acct ON login_logs(case_id, login_account);
