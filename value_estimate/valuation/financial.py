"""金融股估值：银行 RIM/DDM、保险 P-EV、券商/保险兜底 P-B（valuation-engine spec）。

金融股自由现金流概念失效，故全部走基于净资产/ROE 的剩余收益与股利模型。
"""

from __future__ import annotations

from value_estimate.params.assumptions import Assumptions
from value_estimate.schema import CompanyData, ModelUnavailableError
from value_estimate.valuation.base import ModelResult, normalized_roe


def _justified_pb(bvps: float | None, roe: float, r: float, g: float) -> float:
    """剩余收益派生的合理 P/B = (ROE − g)/(r − g)，再乘 BVPS。"""
    if bvps is None:
        raise ModelUnavailableError("P-B", "缺少每股净资产(BVPS)")
    g = min(g, r - 0.01)  # 防止终值发散
    if r <= g:
        raise ModelUnavailableError("P-B", "折现率不高于增长率，无法估值")
    pb = (roe - g) / (r - g)
    return bvps * pb


def rim_bank(company: CompanyData, a: Assumptions) -> ModelResult:
    bvps = company.latest().bvps
    roe = normalized_roe(company)
    r = a.wacc  # 视作权益成本
    vps = _justified_pb(bvps, roe, r, a.perpetual_growth)
    pb = vps / bvps if bvps else None
    note = (f"BVPS {bvps:.1f} × 合理P/B {pb:.2f}（ROE {roe:.1%}, 权益成本 {r:.1%}, "
            f"长期增长 {min(a.perpetual_growth, r-0.01):.1%}）")
    return ModelResult("剩余收益模型 RIM", True, vps, note, {"roe": roe, "implied_pb": pb})


def ddm_bank(company: CompanyData, a: Assumptions) -> ModelResult:
    d0 = company.latest().dividend_per_share
    if d0 is None:
        raise ModelUnavailableError("股利贴现 DDM", "缺少每股股利数据")
    g = min(a.perpetual_growth, a.wacc - 0.01)
    vps = d0 * (1 + g) / (a.wacc - g)
    note = f"D0 {d0:.2f} × (1+{g:.1%}) ÷ ({a.wacc:.1%}−{g:.1%})"
    return ModelResult("股利贴现 DDM", True, vps, note, {})


def pev_insurance(company: CompanyData, a: Assumptions) -> ModelResult:
    ev_ps = company.market.embedded_value_ps
    if ev_ps is None:
        raise ModelUnavailableError("P/内含价值(EV)", "免费数据缺少内含价值(EV)，已降级至 P-B")
    return ModelResult("P/内含价值(EV)", True, ev_ps, "按每股内含价值估值", {})


def pb_value(company: CompanyData, a: Assumptions, label: str = "P-B 合理估值") -> ModelResult:
    bvps = company.latest().bvps
    roe = normalized_roe(company)
    vps = _justified_pb(bvps, roe, a.wacc, a.perpetual_growth)
    pb = vps / bvps if bvps else None
    note = f"BVPS {bvps:.1f} × 合理P/B {pb:.2f}（ROE {roe:.1%}, 权益成本 {a.wacc:.1%}）"
    return ModelResult(label, True, vps, note, {"roe": roe, "implied_pb": pb})
