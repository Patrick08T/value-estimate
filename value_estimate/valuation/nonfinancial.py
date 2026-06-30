"""非金融实业估值：两阶段 FCFF DCF、EPV、反向 DCF（valuation-engine spec）。"""

from __future__ import annotations

from value_estimate.params.assumptions import Assumptions
from value_estimate.schema import CompanyData, ModelUnavailableError
from value_estimate.valuation.base import (
    ModelResult,
    effective_tax_rate,
    net_debt,
    normalized_ebit,
    normalized_fcff,
    require_shares,
)


def _two_stage_ev(fcf0: float, g: float, years: int, perp_g: float, wacc: float) -> tuple[float, float]:
    """两阶段企业价值现值；返回 (EV, 终值现值)。"""
    pv = 0.0
    fcf = fcf0
    for t in range(1, years + 1):
        fcf = fcf0 * (1 + g) ** t
        pv += fcf / (1 + wacc) ** t
    terminal = fcf * (1 + perp_g) / (wacc - perp_g)  # 末年 FCF 的 Gordon 终值
    pv_terminal = terminal / (1 + wacc) ** years
    return pv + pv_terminal, pv_terminal


def fcff_dcf(company: CompanyData, a: Assumptions) -> ModelResult:
    fcf0 = normalized_fcff(company)
    if fcf0 <= 0:
        raise ModelUnavailableError("两阶段FCFF DCF", "历史自由现金流为负，DCF 不适用")
    shares = require_shares(company)
    ev, pv_terminal = _two_stage_ev(fcf0, a.stage1_growth, a.stage1_years, a.perpetual_growth, a.wacc)
    equity = ev - net_debt(company)
    vps = equity / shares
    terminal_pct = pv_terminal / ev if ev else 0.0
    note = (f"FCF基准 {fcf0/1e8:.0f}亿 · 预测期 {a.stage1_growth:.0%}/{a.stage1_years}年 · "
            f"永续 {a.perpetual_growth:.0%} · WACC {a.wacc:.1%} · 终值占比 {terminal_pct:.0%}")
    if terminal_pct > 0.75:
        note += "（终值占比偏高，估值脆弱）"
    return ModelResult("两阶段FCFF DCF", True, vps, note,
                       {"terminal_pct": terminal_pct, "ev": ev, "equity": equity, "fcf0": fcf0})


def epv(company: CompanyData, a: Assumptions) -> ModelResult:
    ebit = normalized_ebit(company)
    if ebit <= 0:
        raise ModelUnavailableError("EPV 盈利能力价值", "历史经营利润为负，EPV 不适用")
    shares = require_shares(company)
    tax = effective_tax_rate(company)
    nopat = ebit * (1 - tax)
    epv_enterprise = nopat / a.wacc
    equity = epv_enterprise - net_debt(company)
    vps = equity / shares
    note = (f"NOPAT {nopat/1e8:.0f}亿（EBIT {ebit/1e8:.0f}亿×(1−{tax:.0%})）÷ WACC {a.wacc:.1%}"
            "（不含增长，保守地板）")
    return ModelResult("EPV 盈利能力价值", True, vps, note,
                       {"nopat": nopat, "tax": tax, "equity": equity})


def reverse_dcf(company: CompanyData, a: Assumptions) -> ModelResult:
    """反解使内在价值=当前市值的预测期隐含增长率 g*（把预测题翻成判断题）。"""
    fcf0 = normalized_fcff(company)
    if fcf0 <= 0:
        raise ModelUnavailableError("反向DCF（隐含增长率）", "历史自由现金流为负，无法反解")
    mc = company.market.market_cap
    if not mc:
        raise ModelUnavailableError("反向DCF（隐含增长率）", "缺少市值数据")
    target_ev = mc + net_debt(company)

    def diff(g: float) -> float:
        return _two_stage_ev(fcf0, g, a.stage1_years, a.perpetual_growth, a.wacc)[0] - target_ev

    lo, hi = -0.50, 1.00
    note_suffix = ""
    if diff(lo) > 0:
        g_star, note_suffix = lo, "（市场隐含增速 < −50%，已封顶）"
    elif diff(hi) < 0:
        g_star, note_suffix = hi, "（市场隐含增速 > 100%，已封顶）"
    else:
        for _ in range(100):
            mid = (lo + hi) / 2
            if diff(mid) > 0:
                hi = mid
            else:
                lo = mid
        g_star = (lo + hi) / 2

    note = f"当前股价隐含预测期年增速 g* = {g_star:.1%}{note_suffix}；请判断该增速是否可实现"
    return ModelResult("反向DCF（隐含增长率）", True, None, note, {"implied_growth": g_star})
