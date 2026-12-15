"""通用常量：角色、账户渠道、标记等。"""
from __future__ import annotations

ROLES = [
    ("suspect", "嫌疑人"),
    ("victim", "受害人"),
    ("middle", "中间人"),
    ("merchant", "商户"),
    ("witness", "证人"),
    ("whitelist", "白名单"),
    ("other", "其他"),
]
ROLE_MAP = dict(ROLES)

KINDS = [("person", "人员"), ("company", "单位")]
KIND_MAP = dict(KINDS)

CHANNELS = [("bank", "银行卡"), ("wechat", "微信"), ("alipay", "支付宝"), ("other", "其他")]
CHANNEL_MAP = dict(CHANNELS)

FLAGS = [("suspicious", "可疑"), ("key", "重点"), ("verified", "已核实")]
FLAG_MAP = dict(FLAGS)

COMPLETENESS = ["完整", "部分", "待确认"]

# ---------------------------------------------------------------- 可疑特征：海外消费
# 境外国家/地区识别：label -> 关键词（命中即认定发生在该国/地区）
FOREIGN_COUNTRIES: list[tuple[str, list[str]]] = [
    ("香港", ["香港", "中国香港", "港币", "hkd", "hong kong", "hongkong"]),
    ("澳门", ["澳门", "中国澳门", "澳门币", "葡币", "mop", "macau", "macao"]),
    ("台湾", ["台湾", "中国台湾", "台币", "新台币", "twd", "taiwan"]),
    ("美国", ["美国", "美金", "美元", "usd", "america", "united states"]),
    ("日本", ["日本", "日元", "日币", "jpy", "japan", "tokyo", "东京"]),
    ("韩国", ["韩国", "韩元", "韩币", "krw", "korea", "首尔"]),
    ("泰国", ["泰国", "泰铢", "thb", "thailand", "曼谷", "芭提雅"]),
    ("新加坡", ["新加坡", "新币", "sgd", "singapore"]),
    ("马来西亚", ["马来西亚", "马币", "林吉特", "myr", "malaysia", "吉隆坡"]),
    ("英国", ["英国", "英镑", "gbp", "伦敦", "london", "united kingdom"]),
    ("澳大利亚", ["澳大利亚", "澳洲", "澳元", "aud", "australia", "悉尼", "墨尔本"]),
    ("加拿大", ["加拿大", "加元", "cad", "canada"]),
    ("法国", ["法国", "欧元区", "巴黎", "france", "paris"]),
    ("德国", ["德国", "柏林", "germany", "berlin"]),
    ("阿联酋", ["阿联酋", "迪拜", "迪拉姆", "aed", "dubai"]),
    ("菲律宾", ["菲律宾", "比索", "php", "philippines", "马尼拉"]),
    ("越南", ["越南", "越南盾", "vnd", "vietnam"]),
    ("缅甸", ["缅甸", "缅币", "myanmar"]),
    ("柬埔寨", ["柬埔寨", "瑞尔", "cambodia", "金边"]),
    ("印度尼西亚", ["印度尼西亚", "印尼", "印尼盾", "idr", "indonesia", "雅加达"]),
]
# 仅表示“境外/跨境”，但无法判断具体国家地区的通用标记
FOREIGN_GENERIC = [
    "境外", "跨境", "海外", "国外", "国际", "全球购", "海外购", "跨境购",
    "境外刷卡", "境外消费", "境外支付", "外币", "海外交易", "出境",
]
FOREIGN_COUNTRY_MAP = {k: v for k, v in FOREIGN_COUNTRIES}

# ---------------------------------------------------------------- 电商交叉
ECOMMERCE_PLATFORMS = [
    ("taobao", "淘宝"), ("tmall", "天猫"), ("xianyu", "闲鱼"),
    ("jd", "京东"), ("pdd", "拼多多"), ("douyin", "抖音电商"), ("other", "其他"),
]
ECOMMERCE_PLATFORM_MAP = dict(ECOMMERCE_PLATFORMS)

SHOP_COMPLETE_OPTIONS = ["完整", "待完善", "裸店", "空壳"]

# ---------------------------------------------------------------- 账户登录
LOGIN_PLATFORMS = [
    ("alipay", "支付宝"), ("taobao", "淘宝"), ("wechat", "微信"), ("xianyu", "闲鱼"), ("other", "其他"),
]
LOGIN_PLATFORM_MAP = dict(LOGIN_PLATFORMS)
