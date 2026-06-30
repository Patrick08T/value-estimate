"""内部统一数据 schema 与错误类型。

这是数据接入层与下游（排雷/估值/报告）之间的契约：所有数据源都先归一化
为这里定义的结构，下游只依赖本模块、不直接接触 AKShare 字段（design 决策 2）。

错误哲学（design 决策 7）：信任免费数据原值，不猜测/不近似/不手填；当必需
字段缺失或拉取失败时直接抛 DataUnavailableError，由上层决定逐模型降级
（design 决策 9）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


# --------------------------------------------------------------------------- #
# 错误类型
# --------------------------------------------------------------------------- #
class DataUnavailableError(Exception):
    """必需的数据字段缺失或拉取失败时抛出（失败即报错，不静默填充）。"""

    def __init__(self, field_name: str, reason: str = ""):
        self.field_name = field_name
        self.reason = reason
        msg = f"数据不可用：{field_name}"
        if reason:
            msg += f"（{reason}）"
        super().__init__(msg)


class ModelUnavailableError(Exception):
    """某个估值模型因输入缺失而无法计算时抛出，用于逐模型降级（design 决策 9）。"""

    def __init__(self, model: str, reason: str):
        self.model = model
        self.reason = reason
        super().__init__(f"模型不可用：{model}（{reason}）")


class ParameterError(ValueError):
    """用户参数越界或不合理时抛出（design 决策 4）。"""


# --------------------------------------------------------------------------- #
# 行业分类
# --------------------------------------------------------------------------- #
class FinancialSubtype(str, Enum):
    BANK = "bank"          # 银行
    INSURANCE = "insurance"  # 保险
    BROKER = "broker"      # 券商
    NONE = "none"          # 非金融实业


# --------------------------------------------------------------------------- #
# 财务报表（单期，已归一化）
# --------------------------------------------------------------------------- #
@dataclass
class FinancialPeriod:
    """单个会计期的三大报表关键科目（单位：元）。缺失字段为 None。"""

    period: str  # 报告期，如 "2023" 或 "2023-12-31"
    # 利润表
    revenue: float | None = None              # 营业收入
    net_profit: float | None = None           # 净利润（归母）
    net_profit_deducted: float | None = None  # 扣非净利润
    operating_profit: float | None = None     # 营业利润（近似 EBIT）
    income_tax: float | None = None           # 所得税费用
    total_profit: float | None = None         # 利润总额（税前）
    # 现金流量表
    operating_cash_flow: float | None = None  # 经营活动现金流净额
    capex: float | None = None                # 资本开支（购建固定/无形/其他长期资产）
    # 资产负债表
    total_assets: float | None = None         # 总资产
    net_assets: float | None = None           # 归母净资产（股东权益）
    total_liabilities: float | None = None    # 总负债
    interest_bearing_debt: float | None = None  # 有息负债（短借+长借+应付债券等）
    cash_and_equivalents: float | None = None   # 货币资金
    accounts_receivable: float | None = None  # 应收账款
    inventory: float | None = None            # 存货
    goodwill: float | None = None             # 商誉
    # 每股 / 比率
    eps: float | None = None                  # 每股收益
    bvps: float | None = None                 # 每股净资产
    roe: float | None = None                  # 净资产收益率（小数，如 0.18）
    dividend_per_share: float | None = None   # 每股股利（税前）

    def require(self, name: str) -> float:
        """取必需字段，缺失则抛 DataUnavailableError。"""
        value = getattr(self, name, None)
        if value is None:
            raise DataUnavailableError(f"{self.period}.{name}", "财报字段缺失")
        return value


# --------------------------------------------------------------------------- #
# 行情 / 估值指标快照
# --------------------------------------------------------------------------- #
@dataclass
class MarketSnapshot:
    price: float | None = None          # 当前股价
    market_cap: float | None = None     # 总市值
    total_shares: float | None = None   # 总股本（股）
    pe_ttm: float | None = None         # 市盈率 TTM
    pb: float | None = None             # 市净率
    dividend_yield: float | None = None  # 股息率（小数）
    embedded_value_ps: float | None = None  # 每股内含价值（保险用，常缺失）

    def require(self, name: str) -> float:
        value = getattr(self, name, None)
        if value is None:
            raise DataUnavailableError(f"market.{name}", "行情字段缺失")
        return value


# --------------------------------------------------------------------------- #
# 历史估值序列（用于分位计算）
# --------------------------------------------------------------------------- #
@dataclass
class ValuationHistory:
    pe_series: list[float] = field(default_factory=list)  # 历史 PE(TTM)
    pb_series: list[float] = field(default_factory=list)  # 历史 PB
    years_covered: float = 0.0                            # 序列覆盖年数


# --------------------------------------------------------------------------- #
# 公司聚合数据（数据接入层输出的最终对象）
# --------------------------------------------------------------------------- #
@dataclass
class CompanyData:
    code: str
    name: str
    industry_board: str                  # 交易所/东财行业板块（design 决策 5）
    financial_subtype: FinancialSubtype  # 行业分流结果
    periods: list[FinancialPeriod]       # 多期财报，按时间升序
    market: MarketSnapshot
    history: ValuationHistory
    pledge_ratio: float | None = None    # 控股股东质押比例（小数），常缺失
    data_source: str = "akshare"         # 实际数据源标注

    @property
    def is_financial(self) -> bool:
        return self.financial_subtype is not FinancialSubtype.NONE

    def latest(self) -> FinancialPeriod:
        if not self.periods:
            raise DataUnavailableError("financial_periods", "无任何财报期")
        return self.periods[-1]

    def latest_n(self, n: int) -> list[FinancialPeriod]:
        return self.periods[-n:]
