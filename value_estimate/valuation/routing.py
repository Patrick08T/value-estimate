"""行业分流路由 + 逐模型降级（valuation-engine spec / design 决策 5、9）。

按金融子类选择模型组合；每个模型独立 try，数据缺失只让该模型“不可用”，
其余照常输出（design 决策 9 的模型粒度降级）。
"""

from __future__ import annotations

from value_estimate.params.assumptions import Assumptions
from value_estimate.schema import (
    CompanyData,
    DataUnavailableError,
    FinancialSubtype,
    ModelUnavailableError,
)
from value_estimate.valuation import financial as fin
from value_estimate.valuation import nonfinancial as nf
from value_estimate.valuation.base import ModelResult
from value_estimate.valuation.percentile import valuation_percentile


def _safe(name: str, fn) -> ModelResult:
    try:
        return fn()
    except (ModelUnavailableError, DataUnavailableError) as exc:
        reason = getattr(exc, "reason", str(exc))
        return ModelResult(name, False, None, reason, {})


def evaluate(company: CompanyData, a: Assumptions) -> dict:
    """运行该标的适配的全部估值模型，返回结构化结果。"""
    st = company.financial_subtype
    models: list[ModelResult] = []
    implied_growth = None

    if st is FinancialSubtype.NONE:
        models.append(_safe("两阶段FCFF DCF", lambda: nf.fcff_dcf(company, a)))
        models.append(_safe("EPV 盈利能力价值", lambda: nf.epv(company, a)))
        rev = _safe("反向DCF（隐含增长率）", lambda: nf.reverse_dcf(company, a))
        models.append(rev)
        if rev.available:
            implied_growth = rev.extra.get("implied_growth")

    elif st is FinancialSubtype.BANK:
        models.append(_safe("剩余收益模型 RIM", lambda: fin.rim_bank(company, a)))
        models.append(_safe("股利贴现 DDM", lambda: fin.ddm_bank(company, a)))

    elif st is FinancialSubtype.INSURANCE:
        models.append(_safe("P/内含价值(EV)", lambda: fin.pev_insurance(company, a)))
        models.append(_safe("P-B 合理估值", lambda: fin.pb_value(company, a)))

    elif st is FinancialSubtype.BROKER:
        models.append(_safe("P-B × 合理ROE", lambda: fin.pb_value(company, a, "P-B × 合理ROE")))

    return {
        "subtype": st,
        "models": models,
        "percentile": valuation_percentile(company),
        "implied_growth": implied_growth,
    }
