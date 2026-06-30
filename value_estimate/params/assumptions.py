"""估值假设参数与本土化默认值（valuation-parameters spec / design 决策 4）。

边界（design 决策 7）：这里管理的是“假设参数”（g/WACC/安全边际/无风险利率），
可用本土化默认值、也可被用户覆盖——与“数据输入失败即报错”不冲突。
无风险利率优先实时拉 10Y 国债，失败回退兜底常数并标注。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from value_estimate.config import DEFAULTS, PARAM_BOUNDS
from value_estimate.data import cache
from value_estimate.schema import ParameterError


@dataclass
class Assumptions:
    risk_free_rate: float
    equity_risk_premium: float
    perpetual_growth: float
    stage1_growth: float
    stage1_years: int
    wacc: float
    margin_of_safety: float
    sources: dict[str, str] = field(default_factory=dict)  # 参数 -> 来源标注

    def label(self, key: str) -> str:
        return self.sources.get(key, "默认")


def fetch_risk_free_rate() -> tuple[float, str]:
    """实时获取 10 年期中国国债收益率（小数）；失败回退兜底常数并标注来源。"""
    try:
        import akshare as ak
        df = cache.cached("rf_10y", "trade_day", lambda: ak.bond_zh_us_rate())
        col = next(c for c in df.columns if "中国" in c and "10年" in c)
        series = df[col].dropna()
        rate = float(series.iloc[-1]) / 100.0
        date_col = next((c for c in df.columns if "日期" in c), None)
        when = str(df[date_col].iloc[-1]) if date_col else ""
        if 0 < rate < 0.10:
            return rate, f"10Y 国债实时（{when}）"
    except Exception:
        pass
    return DEFAULTS["risk_free_rate"], "兜底估计（实时获取失败）"


def _check_bound(key: str, value: float) -> None:
    if key in PARAM_BOUNDS:
        lo, hi = PARAM_BOUNDS[key]
        if not (lo <= value <= hi):
            raise ParameterError(f"{key} = {value} 越界，应在 [{lo}, {hi}]")


def build_assumptions(overrides: dict | None = None) -> Assumptions:
    """组装假设参数：本土化默认 + 用户覆盖 + 范围/逻辑校验（含 g < WACC 硬约束）。"""
    overrides = overrides or {}
    sources: dict[str, str] = {}

    # 无风险利率：用户覆盖 > 实时 > 兜底
    if "risk_free_rate" in overrides:
        rf = float(overrides["risk_free_rate"])
        sources["risk_free_rate"] = "用户自定义"
    else:
        rf, rf_label = fetch_risk_free_rate()
        sources["risk_free_rate"] = rf_label

    def resolve(key: str, default):
        if key in overrides:
            sources[key] = "用户自定义"
            return overrides[key]
        sources[key] = "默认（本土化）"
        return default

    erp = float(resolve("equity_risk_premium", DEFAULTS["equity_risk_premium"]))
    perp_g = float(resolve("perpetual_growth", DEFAULTS["perpetual_growth"]))
    s1_g = float(resolve("stage1_growth", DEFAULTS["stage1_growth"]))
    s1_y = int(resolve("stage1_years", DEFAULTS["stage1_years"]))
    mos = float(resolve("margin_of_safety", DEFAULTS["margin_of_safety"]))

    # WACC/要求回报：用户覆盖 > 默认 rf + ERP
    if "wacc" in overrides:
        wacc = float(overrides["wacc"])
        sources["wacc"] = "用户自定义"
    else:
        wacc = rf + erp
        sources["wacc"] = "默认（无风险利率 + ERP）"

    # 范围校验
    for key, val in [
        ("risk_free_rate", rf), ("equity_risk_premium", erp),
        ("perpetual_growth", perp_g), ("stage1_growth", s1_g),
        ("wacc", wacc), ("margin_of_safety", mos),
    ]:
        _check_bound(key, val)
    if s1_y < 1 or s1_y > 30:
        raise ParameterError(f"预测期年数 = {s1_y} 越界，应在 [1, 30]")

    # 硬约束：永续增长率必须显著低于折现率（否则 Gordon 终值发散）
    if perp_g >= wacc - 0.005:
        raise ParameterError(
            f"永续增长率（{perp_g:.1%}）必须显著低于折现率/WACC（{wacc:.1%}）")

    return Assumptions(
        risk_free_rate=rf, equity_risk_premium=erp, perpetual_growth=perp_g,
        stage1_growth=s1_g, stage1_years=s1_y, wacc=wacc,
        margin_of_safety=mos, sources=sources,
    )
