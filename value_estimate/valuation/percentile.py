"""PE/PB 历史分位温度计（valuation-engine spec）。"""

from __future__ import annotations

from value_estimate.schema import CompanyData


def percentile_of(series: list[float], value: float | None) -> float | None:
    if not series or value is None:
        return None
    return sum(1 for x in series if x <= value) / len(series)


def valuation_percentile(company: CompanyData) -> dict:
    h, m = company.history, company.market
    pe_p = percentile_of(h.pe_series, m.pe_ttm)
    pb_p = percentile_of(h.pb_series, m.pb)
    note = "历史样本不足，分位仅供参考" if h.years_covered < 3 else ""
    return {
        "pe_ttm": m.pe_ttm, "pb": m.pb,
        "pe_percentile": pe_p, "pb_percentile": pb_p,
        "years": h.years_covered, "note": note,
    }
