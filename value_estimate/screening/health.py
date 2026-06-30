"""财务排雷体检（financial-health-screening spec / design 决策 1）。

估值前置闸：信任财报数值，但对造假/虚胖信号打分。规则触发只是“风险提示”，
不等于“确诊造假”。金融股的现金流/营运资本类规则不适用，自动跳过并标注。
高风险 → 置 degraded 标记，下游报告降级（design 决策 9 的整页降级条件之一）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from value_estimate.config import SCREENING_THRESHOLDS as T
from value_estimate.schema import CompanyData

_RED, _WARN = "red", "warn"
_PENALTY = {"red": 25, "warn": 10}


@dataclass
class RuleResult:
    name: str
    triggered: bool | None  # None = 数据不足/不适用，未检测
    severity: str           # red / warn / info
    detail: str             # 数值依据

    @property
    def hit(self) -> bool:
        return self.triggered is True


@dataclass
class HealthReport:
    score: int
    level: str               # 健康 / 关注 / 高风险
    degraded: bool           # 高风险前置闸
    rules: list[RuleResult] = field(default_factory=list)

    @property
    def red_flags(self) -> list[RuleResult]:
        return [r for r in self.rules if r.hit and r.severity == _RED]


def _cum(periods, attr):
    vals = [getattr(p, attr) for p in periods if getattr(p, attr) is not None]
    return sum(vals) if vals else None


def _growth(first, last):
    if first is None or last is None or first == 0:
        return None
    return last / first - 1.0


def _profit_quality(c: CompanyData) -> list[RuleResult]:
    rules = []
    # 累计净现比（金融股不适用）
    if c.is_financial:
        rules.append(RuleResult("盈利含金量（净现比）", None, _RED, "金融股现金流口径特殊，不适用"))
    else:
        ocf = _cum(c.periods, "operating_cash_flow")
        npf = _cum(c.periods, "net_profit")
        if ocf is None or npf is None or npf <= 0:
            rules.append(RuleResult("盈利含金量（净现比）", None, _RED, "数据不足或净利非正，未检测"))
        else:
            ratio = ocf / npf
            hit = ratio < T["cash_to_profit_min"]
            rules.append(RuleResult(
                "盈利含金量（净现比）", hit, _RED,
                f"累计经营现金流/净利润 = {ratio:.2f}（阈值 {T['cash_to_profit_min']}）"))
    # 扣非占比
    p = c.latest()
    if p.net_profit and p.net_profit_deducted is not None and p.net_profit > 0:
        ratio = p.net_profit_deducted / p.net_profit
        hit = ratio < T["deducted_ratio_min"]
        rules.append(RuleResult(
            "利润依赖非经常性损益", hit, _WARN,
            f"扣非净利/净利 = {ratio:.2f}（阈值 {T['deducted_ratio_min']}）"))
    else:
        rules.append(RuleResult("利润依赖非经常性损益", None, _WARN, "数据不足，未检测"))
    return rules


def _asset_quality(c: CompanyData) -> list[RuleResult]:
    rules = []
    p = c.latest()
    # 商誉/净资产
    if p.goodwill is not None and p.net_assets:
        ratio = p.goodwill / p.net_assets
        hit = ratio > T["goodwill_to_equity_max"]
        rules.append(RuleResult(
            "高商誉减值风险", hit, _RED,
            f"商誉/净资产 = {ratio:.1%}（阈值 {T['goodwill_to_equity_max']:.0%}）"))
    else:
        rules.append(RuleResult("高商誉减值风险", False, _RED, "无商誉或数据缺失"))

    # 应收/存货增速 vs 营收增速（金融股不适用）
    if c.is_financial:
        rules.append(RuleResult("营运资本异常", None, _WARN, "金融股不适用"))
    elif len(c.periods) >= 2:
        first, last = c.periods[0], c.periods[-1]
        rev_g = _growth(first.revenue, last.revenue)
        recv_g = _growth(first.accounts_receivable, last.accounts_receivable)
        inv_g = _growth(first.inventory, last.inventory)
        worst = max([g for g in (recv_g, inv_g) if g is not None], default=None)
        if rev_g is None or worst is None or rev_g <= 0:
            rules.append(RuleResult("营运资本异常", None, _WARN, "数据不足或营收零增长，未检测"))
        else:
            hit = worst > T["recv_growth_gap"] * rev_g
            rules.append(RuleResult(
                "营运资本异常", hit, _WARN,
                f"应收/存货增速 {worst:.0%} vs 营收增速 {rev_g:.0%}（{first.period}→{last.period}）"))
    else:
        rules.append(RuleResult("营运资本异常", None, _WARN, "期数不足，未检测"))
    return rules


def _solvency_governance(c: CompanyData) -> list[RuleResult]:
    rules = []
    p = c.latest()
    # 存贷双高（金融股不适用）
    if c.is_financial:
        rules.append(RuleResult("存贷双高", None, _RED, "金融股不适用"))
    elif p.cash_and_equivalents is not None and p.interest_bearing_debt is not None and p.total_assets:
        cash_r = p.cash_and_equivalents / p.total_assets
        debt_r = p.interest_bearing_debt / p.total_assets
        hit = cash_r > 0.3 and debt_r > 0.3
        rules.append(RuleResult(
            "存贷双高", hit, _RED,
            f"货币资金/总资产 {cash_r:.0%}、有息负债/总资产 {debt_r:.0%}"))
    else:
        rules.append(RuleResult("存贷双高", False, _RED, "无有息负债或数据缺失"))

    # 有息负债压力（金融股不适用——杠杆是其经营常态）
    if c.is_financial:
        rules.append(RuleResult("有息负债压力", None, _WARN, "金融股不适用"))
    elif p.interest_bearing_debt is not None and p.net_assets:
        ratio = p.interest_bearing_debt / p.net_assets
        hit = ratio > 1.0
        rules.append(RuleResult(
            "有息负债压力", hit, _WARN, f"有息负债/净资产 = {ratio:.2f}"))
    else:
        rules.append(RuleResult("有息负债压力", False, _WARN, "无有息负债或数据缺失"))

    # 大股东质押（数据 best-effort，常未获取）
    if c.pledge_ratio is None:
        rules.append(RuleResult("大股东高质押", None, _WARN, "质押数据未获取，未检测"))
    else:
        hit = c.pledge_ratio > T["pledge_ratio_max"]
        rules.append(RuleResult(
            "大股东高质押", hit, _WARN,
            f"控股股东质押比例 = {c.pledge_ratio:.0%}（阈值 {T['pledge_ratio_max']:.0%}）"))
    return rules


def screen(c: CompanyData) -> HealthReport:
    """运行全部排雷规则，汇总评分与等级（design 决策 1 前置闸）。"""
    rules: list[RuleResult] = []
    rules += _profit_quality(c)
    rules += _asset_quality(c)
    rules += _solvency_governance(c)

    score = 100
    for r in rules:
        if r.hit:
            score -= _PENALTY.get(r.severity, 0)
    score = max(0, score)

    if score >= 80:
        level = "健康"
    elif score >= 60:
        level = "关注"
    else:
        level = "高风险"

    return HealthReport(score=score, level=level, degraded=(level == "高风险"), rules=rules)
