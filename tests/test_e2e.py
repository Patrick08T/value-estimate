"""端到端 / 验证（tasks 8.1–8.5）。

可直接运行：.venv/bin/python tests/test_e2e.py
- 8.1/8.2 用真实样本（茅台/招行）跑通并验证行业分流
- 8.3/8.5 用合成 fixture 确定性验证排雷闸与逐模型降级（不依赖特定行情）
- 8.4 验证参数覆盖、范围校验、无风险利率
"""

from __future__ import annotations

from value_estimate.params.assumptions import build_assumptions, fetch_risk_free_rate
from value_estimate.report.builder import build_report
from value_estimate.schema import (
    CompanyData,
    DataUnavailableError,
    FinancialPeriod,
    FinancialSubtype,
    MarketSnapshot,
    ParameterError,
    ValuationHistory,
)


# --------------------------------------------------------------------------- #
# 合成 fixture
# --------------------------------------------------------------------------- #
def _market():
    return MarketSnapshot(price=10.0, market_cap=1e9, total_shares=1e8, pe_ttm=15.0, pb=2.0)


def _history():
    return ValuationHistory(pe_series=[10, 15, 20, 25, 30], pb_series=[1, 2, 3, 4, 5], years_covered=5.0)


def make_high_risk() -> CompanyData:
    """低净现比 + 高商誉 + 存贷双高 → 应判高风险。"""
    periods = []
    for i, yr in enumerate(["2023", "2024", "2025"]):
        periods.append(FinancialPeriod(
            period=yr, revenue=1000 * (1 + 0.1 * i), net_profit=100,
            net_profit_deducted=50, operating_profit=120, income_tax=20, total_profit=130,
            operating_cash_flow=20, capex=10, total_assets=1000, net_assets=100,
            total_liabilities=900, interest_bearing_debt=400, cash_and_equivalents=400,
            accounts_receivable=200 * (1 + 0.5 * i), inventory=100, goodwill=50,
            eps=1.0, bvps=1.0, roe=1.0))
    return CompanyData("000001", "高风险样本", "测试", FinancialSubtype.NONE,
                       periods, _market(), _history())


def make_negative_fcf() -> CompanyData:
    """FCF 为负 → DCF/反向DCF 不可用，EPV 可用（逐模型降级）。"""
    periods = []
    for yr in ["2023", "2024", "2025"]:
        periods.append(FinancialPeriod(
            period=yr, revenue=1000, net_profit=80, net_profit_deducted=78,
            operating_profit=100, income_tax=20, total_profit=100,
            operating_cash_flow=10, capex=100,  # FCF = -90
            total_assets=1000, net_assets=500, total_liabilities=500,
            interest_bearing_debt=0, cash_and_equivalents=200,
            accounts_receivable=100, inventory=100, goodwill=0,
            eps=0.8, bvps=5.0, roe=0.16))
    return CompanyData("000002", "负FCF样本", "测试", FinancialSubtype.NONE,
                       periods, _market(), _history())


# --------------------------------------------------------------------------- #
# 测试
# --------------------------------------------------------------------------- #
def test_8_1_nonfinancial_real():
    from value_estimate.data.source import fetch_company
    c = fetch_company("600519")
    assert c.financial_subtype is FinancialSubtype.NONE
    r = build_report(c)
    names = {m.name for m in r.models if m.available}
    assert "两阶段FCFF DCF" in names and "EPV 盈利能力价值" in names
    assert r.value_center and r.buy_price_cap and r.implied_growth is not None
    print(f"  8.1 茅台 OK: 中枢{r.value_center:.0f} 买入上限{r.buy_price_cap:.0f} g*{r.implied_growth:.1%} 结论[{r.verdict}]")


def test_8_2_bank_real():
    from value_estimate.data.source import fetch_company
    c = fetch_company("600036")
    assert c.financial_subtype is FinancialSubtype.BANK, f"期望 BANK 实得 {c.financial_subtype}"
    r = build_report(c)
    names = {m.name for m in r.models}
    assert "剩余收益模型 RIM" in names, "银行应走 RIM"
    assert "两阶段FCFF DCF" not in names, "银行不应走 DCF"
    rim = next(m for m in r.models if m.name == "剩余收益模型 RIM")
    assert rim.available and rim.value_per_share, "RIM 应可用"
    print(f"  8.2 招行 OK: 子类BANK 走RIM={rim.value_per_share:.1f} 未走DCF ✓ 现价{c.market.price}")


def test_8_3_screening_gate():
    c = make_high_risk()
    r = build_report(c)
    assert r.health.level == "高风险", f"期望高风险 实得 {r.health.level}({r.health.score})"
    assert r.page_degraded and r.degrade_reason, "高风险应触发整页降级"
    reds = [x.name for x in r.health.red_flags]
    print(f"  8.3 排雷闸 OK: {r.health.score}/{r.health.level} 降级✓ 红线={reds}")


def test_8_4_params():
    # 覆盖 WACC 改变估值
    from value_estimate.data.source import fetch_company
    c = fetch_company("600519")
    base = build_report(c)
    hi = build_report(c, {"wacc": 0.12})
    assert hi.value_center < base.value_center, "提高 WACC 应降低估值"
    # 范围/逻辑校验
    try:
        build_assumptions({"perpetual_growth": 0.05, "wacc": 0.05})
        raise AssertionError("g>=WACC 未报错")
    except ParameterError:
        pass
    try:
        build_assumptions({"margin_of_safety": -0.1})
        raise AssertionError("越界未报错")
    except ParameterError:
        pass
    # 无风险利率
    rf, src = fetch_risk_free_rate()
    assert 0 < rf < 0.10
    a = build_assumptions({"risk_free_rate": 0.03})
    assert a.label("risk_free_rate") == "用户自定义"
    print(f"  8.4 参数 OK: WACC↑使中枢 {base.value_center:.0f}→{hi.value_center:.0f}; 校验拦截; rf={rf:.2%}({src})")


def test_8_5_errors_and_degradation():
    from value_estimate.data.source import fetch_company
    # 非法/无法识别代码 → DataUnavailableError
    for bad in ["12345", "999999"]:
        try:
            fetch_company(bad)
            raise AssertionError(f"{bad} 未报错")
        except DataUnavailableError:
            pass
    # 逐模型降级：负 FCF → DCF/反向不可用，EPV 可用，整页不降级
    r = build_report(make_negative_fcf())
    by = {m.name: m for m in r.models}
    assert not by["两阶段FCFF DCF"].available and by["两阶段FCFF DCF"].note
    assert not by["反向DCF（隐含增长率）"].available
    assert by["EPV 盈利能力价值"].available
    assert not r.page_degraded, "有可用模型时不应整页降级"
    print(f"  8.5 报错/降级 OK: 非法代码报错; DCF不可用({by['两阶段FCFF DCF'].note[:16]}…) EPV可用 整页不降级")


if __name__ == "__main__":
    tests = [
        ("8.1 非金融真实样本", test_8_1_nonfinancial_real),
        ("8.2 银行真实样本", test_8_2_bank_real),
        ("8.3 排雷前置闸", test_8_3_screening_gate),
        ("8.4 参数覆盖与校验", test_8_4_params),
        ("8.5 报错与逐模型降级", test_8_5_errors_and_degradation),
    ]
    failed = 0
    for title, fn in tests:
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"  ❌ {title} FAIL: {type(exc).__name__}: {exc}")
    print(f"\n{'✅ 全部通过' if not failed else f'❌ {failed} 项失败'}（共 {len(tests)} 项）")
