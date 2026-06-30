"""估值模型公共类型与归一化工具。"""

from __future__ import annotations

from dataclasses import dataclass, field

from value_estimate.schema import CompanyData, ModelUnavailableError


@dataclass
class ModelResult:
    name: str
    available: bool
    value_per_share: float | None  # 每股内在价值；反向 DCF 等无价值的模型为 None
    note: str                      # 依据说明，或不可用原因
    extra: dict = field(default_factory=dict)


def _series(company: CompanyData, attr: str, years: int = 3) -> list[float]:
    vals = [getattr(p, attr) for p in company.latest_n(years)]
    return [v for v in vals if v is not None]


def normalized_fcff(company: CompanyData, years: int = 3) -> float:
    """归一化自由现金流 = 近 N 年 (经营现金流 − 资本开支) 的均值。"""
    fcfs = []
    for p in company.latest_n(years):
        if p.operating_cash_flow is not None and p.capex is not None:
            fcfs.append(p.operating_cash_flow - p.capex)
    if not fcfs:
        raise ModelUnavailableError("FCFF", "缺少经营现金流或资本开支数据")
    return sum(fcfs) / len(fcfs)


def normalized_ebit(company: CompanyData, years: int = 3) -> float:
    vals = _series(company, "operating_profit", years)
    if not vals:
        raise ModelUnavailableError("EBIT", "缺少营业利润数据")
    return sum(vals) / len(vals)


def normalized_roe(company: CompanyData, years: int = 3) -> float:
    vals = _series(company, "roe", years)
    if not vals:
        raise ModelUnavailableError("ROE", "缺少 ROE 数据")
    return sum(vals) / len(vals)


def net_debt(company: CompanyData) -> float:
    """净负债 = 有息负债 − 货币资金（缺失按 0 处理，现金充裕则为负）。"""
    p = company.latest()
    debt = p.interest_bearing_debt or 0.0
    cash = p.cash_and_equivalents or 0.0
    return debt - cash


def effective_tax_rate(company: CompanyData) -> float:
    p = company.latest()
    if p.income_tax is not None and p.total_profit and p.total_profit > 0:
        rate = p.income_tax / p.total_profit
        return min(max(rate, 0.0), 0.40)
    return 0.25


def require_shares(company: CompanyData) -> float:
    shares = company.market.total_shares
    if not shares:
        raise ModelUnavailableError("总股本", "缺少总股本数据")
    return shares
