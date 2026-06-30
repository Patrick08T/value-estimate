"""项目级配置：缓存目录、超时/重试、本土化参数默认值。"""

from __future__ import annotations

import os
from pathlib import Path

# 缓存目录（design 决策 8：自然失效、无手动刷新）
CACHE_DIR = Path(os.environ.get("VALUE_ESTIMATE_CACHE", Path.home() / ".value_estimate_cache"))

# 数据拉取限频/重试
HTTP_RETRIES = 3
HTTP_RETRY_BACKOFF = 1.5  # 秒，指数退避基数

# 本土化默认参数（design 决策 4 / 决策 7 边界：这些是“假设参数”，可被用户覆盖）
DEFAULTS = {
    "risk_free_rate": 0.026,   # 无风险利率兜底值（10Y 国债拉取失败时使用），实时优先
    "equity_risk_premium": 0.055,  # 股权风险溢价 ERP（A 股区间 5–6%）
    "perpetual_growth": 0.02,  # 永续增长率（锚长期 GDP+通胀，保守取 2%）
    "stage1_growth": 0.05,     # 预测期默认增长率
    "stage1_years": 10,        # 明确预测期年数
    "margin_of_safety": 0.30,  # 安全边际默认 30%
}

# 参数取值范围（用户覆盖时的硬校验，design 决策 4）
PARAM_BOUNDS = {
    "risk_free_rate": (0.0, 0.10),
    "equity_risk_premium": (0.0, 0.15),
    "perpetual_growth": (-0.02, 0.06),
    "stage1_growth": (-0.20, 0.50),
    "wacc": (0.03, 0.25),
    "margin_of_safety": (0.0, 0.80),
}

# 排雷规则阈值（design / financial-health-screening spec）
SCREENING_THRESHOLDS = {
    "cash_to_profit_min": 0.7,      # 累计净现比下限
    "deducted_ratio_min": 0.7,      # 扣非占比下限
    "goodwill_to_equity_max": 0.30,  # 商誉/净资产上限
    "pledge_ratio_max": 0.50,       # 大股东质押比例上限
    "recv_growth_gap": 1.5,         # 应收/存货增速 ÷ 营收增速 上限倍数
}
