"""估值报告聚合（valuation-report spec）。

把数据/排雷/估值/参数汇总为面向 UI 的纯数据结构：区间估值、隐含增长率、
历史分位、风险标签、安全边际买入价、假设与数据来源清单。仅聚合，不含 UI。
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field

from value_estimate.params.assumptions import Assumptions, build_assumptions
from value_estimate.schema import CompanyData, FinancialSubtype
from value_estimate.screening.health import HealthReport, screen
from value_estimate.valuation.base import ModelResult
from value_estimate.valuation.routing import evaluate

# 各子类的“中枢”模型优先级（区间中枢取第一个可用者）
_CENTER_PRIORITY = {
    FinancialSubtype.NONE: ["两阶段FCFF DCF", "EPV 盈利能力价值"],
    FinancialSubtype.BANK: ["剩余收益模型 RIM", "股利贴现 DDM"],
    FinancialSubtype.INSURANCE: ["P/内含价值(EV)", "P-B 合理估值"],
    FinancialSubtype.BROKER: ["P-B × 合理ROE"],
}


@dataclass
class ValuationReport:
    company: CompanyData
    health: HealthReport
    assumptions: Assumptions
    models: list[ModelResult]
    percentile: dict
    implied_growth: float | None
    value_low: float | None
    value_center: float | None
    value_high: float | None
    buy_price_cap: float | None
    current_price: float | None
    verdict: str
    page_degraded: bool
    degrade_reason: str
    assumption_rows: list[dict] = field(default_factory=list)


def _pick_center(models: list[ModelResult], subtype: FinancialSubtype) -> float | None:
    by_name = {m.name: m for m in models if m.available and m.value_per_share is not None}
    for name in _CENTER_PRIORITY.get(subtype, []):
        if name in by_name:
            return by_name[name].value_per_share
    vals = [m.value_per_share for m in by_name.values()]
    return statistics.median(vals) if vals else None


def _verdict(price, low, center, high, buy_cap) -> str:
    if center is None or price is None:
        return "无法给出估值结论"
    if high is not None and price >= high:
        return "偏贵：现价高于估值区间上限"
    if buy_cap is not None and price <= buy_cap:
        return "显著低估：现价低于安全边际买入价上限"
    if price <= center:
        return "合理偏低：现价低于估值中枢、但未到安全边际买点"
    return "合理偏高：现价高于中枢、低于区间上限"


def _assumption_rows(a: Assumptions, c: CompanyData) -> list[dict]:
    pct = lambda x: f"{x:.2%}"
    return [
        {"项": "数据源", "值": c.data_source, "来源": "—"},
        {"项": "行业路径", "值": f"{c.industry_board} → {c.financial_subtype.value}", "来源": "行业分流"},
        {"项": "无风险利率", "值": pct(a.risk_free_rate), "来源": a.label("risk_free_rate")},
        {"项": "股权风险溢价 ERP", "值": pct(a.equity_risk_premium), "来源": a.label("equity_risk_premium")},
        {"项": "WACC/要求回报", "值": pct(a.wacc), "来源": a.label("wacc")},
        {"项": "预测期增长率", "值": f"{pct(a.stage1_growth)} / {a.stage1_years}年", "来源": a.label("stage1_growth")},
        {"项": "永续增长率", "值": pct(a.perpetual_growth), "来源": a.label("perpetual_growth")},
        {"项": "安全边际", "值": f"{a.margin_of_safety:.0%}", "来源": a.label("margin_of_safety")},
    ]


def build_report(company: CompanyData, overrides: dict | None = None) -> ValuationReport:
    a = build_assumptions(overrides)
    health = screen(company)
    ev = evaluate(company, a)
    models = ev["models"]

    value_models = [m for m in models if m.available and m.value_per_share is not None]
    vps_list = [m.value_per_share for m in value_models]
    value_low = min(vps_list) if vps_list else None
    value_high = max(vps_list) if vps_list else None
    value_center = _pick_center(models, ev["subtype"])

    mos = a.margin_of_safety
    buy_cap = value_center * (1 - mos) if value_center is not None else None
    price = company.market.price
    verdict = _verdict(price, value_low, value_center, value_high, buy_cap)

    # 整页降级（design 决策 9）：高风险，或无任何可用估值模型
    page_degraded = health.degraded or not value_models
    if health.degraded:
        degrade_reason = "财务排雷判定为「高风险」，财报可信度存疑，估值仅供参考"
    elif not value_models:
        degrade_reason = "核心估值模型均不可用（数据缺失），无法给出可靠估值"
    else:
        degrade_reason = ""

    return ValuationReport(
        company=company, health=health, assumptions=a, models=models,
        percentile=ev["percentile"], implied_growth=ev["implied_growth"],
        value_low=value_low, value_center=value_center, value_high=value_high,
        buy_price_cap=buy_cap, current_price=price, verdict=verdict,
        page_degraded=page_degraded, degrade_reason=degrade_reason,
        assumption_rows=_assumption_rows(a, company),
    )
