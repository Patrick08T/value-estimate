"""value-estimate · A 股价值投资估算（Streamlit 应用，design 决策 6）。

运行：streamlit run app.py
侧边栏调假设参数（本土化默认、可覆盖），主区渲染：财务排雷体检 + 区间估值
+ 隐含增长率 + PE/PB 历史分位 + 安全边际买入价 + 假设来源清单。
"""

from __future__ import annotations

import plotly.graph_objects as go
import streamlit as st

from value_estimate.config import DEFAULTS
from value_estimate.data.source import fetch_company
from value_estimate.params.assumptions import fetch_risk_free_rate
from value_estimate.report.builder import ValuationReport, build_report
from value_estimate.schema import DataUnavailableError, ParameterError

st.set_page_config(page_title="value-estimate · A股价值估算", page_icon="📈", layout="wide")


@st.cache_data(ttl=3600, show_spinner="正在拉取财报与行情…")
def load_company(code: str):
    """缓存数据拉取，避免反复调参时重复请求触发限频（task 7.6）。"""
    return fetch_company(code)


@st.cache_data(ttl=3600)
def cached_risk_free():
    return fetch_risk_free_rate()


# --------------------------------------------------------------------------- #
# 侧边栏：股票代码 + 假设参数
# --------------------------------------------------------------------------- #
st.sidebar.title("📈 value-estimate")
st.sidebar.caption("A股价值估算 · 个人投资者 · 深挖单家")

code = st.sidebar.text_input("股票代码", value="600519", help="6 位 A 股代码，如 600519 / 000001 / 600036")

rf_rate, rf_src = cached_risk_free()
st.sidebar.metric("无风险利率（10Y国债）", f"{rf_rate:.2%}", help=rf_src)

st.sidebar.markdown("---")
st.sidebar.subheader("假设参数（可调）")

overrides: dict = {}

auto_rf = st.sidebar.checkbox("无风险利率自动获取", value=True)
if not auto_rf:
    overrides["risk_free_rate"] = st.sidebar.number_input(
        "无风险利率", 0.0, 0.10, value=float(rf_rate), step=0.001, format="%.3f")

erp = st.sidebar.slider("股权风险溢价 ERP", 0.0, 0.12, DEFAULTS["equity_risk_premium"], 0.005, format="%.3f")
if abs(erp - DEFAULTS["equity_risk_premium"]) > 1e-9:
    overrides["equity_risk_premium"] = erp

auto_wacc = st.sidebar.checkbox("WACC 自动 = 无风险利率 + ERP", value=True)
if not auto_wacc:
    overrides["wacc"] = st.sidebar.slider("WACC / 要求回报", 0.03, 0.25, 0.09, 0.005, format="%.3f")

s1g = st.sidebar.slider("预测期增长率", -0.20, 0.50, DEFAULTS["stage1_growth"], 0.01, format="%.2f")
if abs(s1g - DEFAULTS["stage1_growth"]) > 1e-9:
    overrides["stage1_growth"] = s1g

s1y = st.sidebar.slider("预测期年数", 5, 20, DEFAULTS["stage1_years"], 1)
if s1y != DEFAULTS["stage1_years"]:
    overrides["stage1_years"] = s1y

pg = st.sidebar.slider("永续增长率", -0.02, 0.06, DEFAULTS["perpetual_growth"], 0.005, format="%.3f")
if abs(pg - DEFAULTS["perpetual_growth"]) > 1e-9:
    overrides["perpetual_growth"] = pg

mos = st.sidebar.slider("安全边际", 0.0, 0.60, DEFAULTS["margin_of_safety"], 0.05, format="%.2f")
if abs(mos - DEFAULTS["margin_of_safety"]) > 1e-9:
    overrides["margin_of_safety"] = mos

run = st.sidebar.button("🔍 分析 / 重新计算", type="primary", width="stretch")


# --------------------------------------------------------------------------- #
# 图表
# --------------------------------------------------------------------------- #
def range_chart(r: ValuationReport) -> go.Figure:
    fig = go.Figure()
    if r.value_low is not None and r.value_high is not None:
        fig.add_trace(go.Scatter(
            x=[r.value_low, r.value_high], y=[0, 0], mode="lines",
            line=dict(width=14, color="rgba(100,150,250,0.45)"), name="估值区间"))
    for value, label, color, symbol in [
        (r.value_center, "中枢", "#2a6fdb", "circle"),
        (r.buy_price_cap, "买入价上限", "#2ca02c", "triangle-up"),
        (r.current_price, "现价", "#d62728", "diamond"),
    ]:
        if value is not None:
            fig.add_trace(go.Scatter(
                x=[value], y=[0], mode="markers+text", name=label,
                marker=dict(size=16, color=color, symbol=symbol),
                text=[f"{label}<br>{value:.0f}"], textposition="top center"))
    fig.update_yaxes(visible=False, range=[-1, 1.5])
    fig.update_layout(height=220, margin=dict(l=10, r=10, t=10, b=10),
                      xaxis_title="每股价值（元）", showlegend=False)
    return fig


def hist_chart(series: list[float], current: float | None, pctl: float | None, title: str) -> go.Figure:
    fig = go.Figure(go.Histogram(x=series, nbinsx=40, marker_color="rgba(100,150,250,0.55)"))
    if current is not None:
        label = f"当前 {current:.2f}"
        if pctl is not None:
            label += f"（第{pctl:.0%}分位）"
        fig.add_vline(x=current, line_color="#d62728", line_width=2,
                      annotation_text=label, annotation_position="top")
    fig.update_layout(height=260, margin=dict(l=10, r=10, t=30, b=10),
                      title=title, yaxis_title="历史天数", showlegend=False)
    return fig


# --------------------------------------------------------------------------- #
# 主区渲染
# --------------------------------------------------------------------------- #
def render(r: ValuationReport) -> None:
    c = r.company
    st.header(f"{c.name} · {c.code}")
    st.caption(f"{c.industry_board} ｜ 子类：{c.financial_subtype.value} ｜ 数据源：{c.data_source}")

    if r.page_degraded:
        st.error(f"⚠️ {r.degrade_reason}")

    # 概览指标
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("现价", f"{r.current_price:.2f}" if r.current_price else "—")
    col2.metric("财务体检", f"{r.health.score} / {r.health.level}")
    if r.value_center is not None:
        col3.metric("估值中枢", f"{r.value_center:.0f}")
    if r.buy_price_cap is not None:
        delta = None
        if r.current_price:
            diff = (r.current_price / r.buy_price_cap - 1)
            delta = f"现价{'高' if diff > 0 else '低'}{abs(diff):.0%}"
        col4.metric("安全边际买入价上限", f"{r.buy_price_cap:.0f}", delta=delta, delta_color="inverse")

    st.info(f"**结论：** {r.verdict}")

    # 估值区间图
    st.subheader("内在价值区间")
    if r.value_center is not None:
        st.plotly_chart(range_chart(r), width="stretch")
    else:
        st.warning("无可用估值模型，无法给出区间。")

    # 模型明细（逐模型降级）
    st.subheader("估值模型明细")
    for m in r.models:
        if m.available:
            val = f"**{m.value_per_share:.0f} 元**" if m.value_per_share is not None else "（仅推断，无价值）"
            st.markdown(f"✅ **{m.name}**：{val}  \n　{m.note}")
        else:
            st.markdown(f"⚠️ **{m.name}**：不可用 — {m.note}")

    # 隐含增长率 + 历史分位
    st.subheader("市场温度计")
    pct = r.percentile
    cols = st.columns(3)
    if r.implied_growth is not None:
        cols[0].metric("反向DCF 隐含年增速 g*", f"{r.implied_growth:.1%}")
    if pct.get("pe_percentile") is not None:
        cols[1].metric(f"PE(TTM) {pct['pe_ttm']:.1f}", f"历史第 {pct['pe_percentile']:.0%} 分位")
    if pct.get("pb_percentile") is not None:
        cols[2].metric(f"PB {pct['pb']:.2f}", f"历史第 {pct['pb_percentile']:.0%} 分位")
    if pct.get("note"):
        st.caption(pct["note"])

    hc1, hc2 = st.columns(2)
    if c.history.pe_series:
        hc1.plotly_chart(hist_chart(c.history.pe_series, pct["pe_ttm"], pct.get("pe_percentile"),
                                    "PE(TTM) 历史分布"), width="stretch")
    if c.history.pb_series:
        hc2.plotly_chart(hist_chart(c.history.pb_series, pct["pb"], pct.get("pb_percentile"),
                                    "PB 历史分布"), width="stretch")

    # 排雷体检明细
    st.subheader(f"财务排雷体检：{r.health.score} / {r.health.level}")
    rows = []
    for rule in r.health.rules:
        status = "🔴 触发" if rule.hit else ("⚪ 未触发" if rule.triggered is False else "➖ 未检测")
        rows.append({"规则": rule.name, "状态": status, "依据": rule.detail})
    st.dataframe(rows, width="stretch", hide_index=True)

    # 假设与数据来源清单
    st.subheader("关键假设与数据来源")
    st.dataframe(r.assumption_rows, width="stretch", hide_index=True)
    st.caption("⚠️ 估值依赖假设、必有误差；本工具给区间与隐含增长率供判断，非精确数字。财务排雷为风险提示，非造假定论。")


# --------------------------------------------------------------------------- #
# 入口
# --------------------------------------------------------------------------- #
# 首次点击「分析」后置 started 标记；其后侧边栏改参会实时重算（fetch 已缓存，重算很快）
if run:
    st.session_state["started"] = True

if st.session_state.get("started"):
    if not code.strip():
        st.info("请输入 A 股代码后点击「分析」。")
    else:
        try:
            company = load_company(code.strip())
            report = build_report(company, overrides)
            render(report)
        except ParameterError as exc:
            st.error(f"参数错误：{exc}")
        except DataUnavailableError as exc:
            st.error(f"数据不可用（信任免费数据、失败即报错）：{exc}")
        except Exception as exc:  # noqa: BLE001
            st.error(f"分析失败：{type(exc).__name__}: {exc}")
else:
    st.title("📈 value-estimate")
    st.markdown("在左侧输入 A 股代码（如 `600519`），调整假设参数后点击 **🔍 分析 / 重新计算**。")
