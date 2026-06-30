"""AKShare 数据源 adapter（design 决策 2/7）。

职责：按代码拉取三大报表、行情/估值历史、行业分类，归一化为 schema.CompanyData。
原则：信任免费数据原值，不跨源拼凑/不猜测/不手填；必需数据缺失或重试仍失败
→ 抛 DataUnavailableError（失败即报错）。AKShare 为唯一主源，Baostock 不在默认路径。
"""

from __future__ import annotations

import time
import warnings

import pandas as pd

from value_estimate.config import HTTP_RETRIES, HTTP_RETRY_BACKOFF
from value_estimate.data import cache
from value_estimate.schema import (
    CompanyData,
    DataUnavailableError,
    FinancialPeriod,
    FinancialSubtype,
    MarketSnapshot,
    ValuationHistory,
)

warnings.filterwarnings("ignore")

# 有息负债的组成科目（东财字段）
_DEBT_FIELDS = [
    "SHORT_LOAN", "LONG_LOAN", "BOND_PAYABLE", "SHORT_BOND_PAYABLE",
    "PERPETUAL_BOND_PAYBALE", "NONCURRENT_LIAB_ONE_YEAR",
]
_MAX_YEARS = 6


# --------------------------------------------------------------------------- #
# 工具
# --------------------------------------------------------------------------- #
def normalize_code(raw: str) -> tuple[str, str]:
    """返回 (纯代码, 带交易所前缀 symbol)。无效代码抛 DataUnavailableError。"""
    code = "".join(ch for ch in str(raw).strip() if ch.isdigit())
    if len(code) != 6:
        raise DataUnavailableError("code", f"非法 A 股代码：{raw!r}")
    if code[0] == "6":
        prefix = "SH"
    elif code[0] in "03":
        prefix = "SZ"
    elif code[0] in "84":
        prefix = "BJ"
    else:
        raise DataUnavailableError("code", f"无法识别交易所：{code}")
    return code, f"{prefix}{code}"


def _ak_call(fn, **kwargs):
    """带重试的 AKShare 调用；重试仍失败或返回空 → DataUnavailableError。"""
    last_err = None
    for attempt in range(HTTP_RETRIES):
        try:
            df = fn(**kwargs)
            if df is None or (hasattr(df, "empty") and df.empty):
                raise ValueError("返回空结果")
            return df
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            if attempt < HTTP_RETRIES - 1:
                time.sleep(HTTP_RETRY_BACKOFF ** attempt)
    raise DataUnavailableError(
        getattr(fn, "__name__", "ak_call"),
        f"拉取失败（重试 {HTTP_RETRIES} 次）：{type(last_err).__name__}: {last_err}",
    ) from last_err


def _num(row: pd.Series, col: str) -> float | None:
    """安全取数：列不存在 / 缺失 / NaN → None。"""
    if col not in row.index:
        return None
    val = row[col]
    try:
        if pd.isna(val):
            return None
    except (TypeError, ValueError):
        pass
    if val is None:
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _sum_fields(row: pd.Series, fields: list[str]) -> float | None:
    vals = [_num(row, f) for f in fields]
    present = [v for v in vals if v is not None]
    return sum(present) if present else None


def _annual_index(df: pd.DataFrame) -> pd.DataFrame:
    """筛年报（REPORT_DATE 以 -12-31 结尾），按日期升序、去重，并以日期字符串为索引。"""
    df = df.copy()
    df["_d"] = df["REPORT_DATE"].astype(str).str[:10]
    df = df[df["_d"].str.endswith("-12-31")]
    return df.drop_duplicates("_d", keep="last").set_index("_d").sort_index()


# --------------------------------------------------------------------------- #
# 原始拉取（带缓存）
# --------------------------------------------------------------------------- #
def _fetch_profit(symbol: str) -> pd.DataFrame:
    import akshare as ak
    return cache.cached(f"profit:{symbol}", "report_period",
                        lambda: _ak_call(ak.stock_profit_sheet_by_report_em, symbol=symbol))


def _fetch_balance(symbol: str) -> pd.DataFrame:
    import akshare as ak
    return cache.cached(f"balance:{symbol}", "report_period",
                        lambda: _ak_call(ak.stock_balance_sheet_by_report_em, symbol=symbol))


def _fetch_cashflow(symbol: str) -> pd.DataFrame:
    import akshare as ak
    return cache.cached(f"cashflow:{symbol}", "report_period",
                        lambda: _ak_call(ak.stock_cash_flow_sheet_by_report_em, symbol=symbol))


def _fetch_value(code: str) -> pd.DataFrame:
    import akshare as ak
    return cache.cached(f"value:{code}", "trade_day",
                        lambda: _ak_call(ak.stock_value_em, symbol=code))


def _fetch_board(code: str) -> str | None:
    """东财行业板块名（design 决策 5）。在 pandas 3.0 下该接口可能报错 → 返回 None。"""
    import akshare as ak
    try:
        info = cache.cached(f"info:{code}", "static",
                            lambda: _ak_call(ak.stock_individual_info_em, symbol=code))
        mapping = dict(zip(info["item"], info["value"]))
        return mapping.get("行业")
    except Exception:
        return None


# --------------------------------------------------------------------------- #
# 行业分流（design 决策 5）
# --------------------------------------------------------------------------- #
def classify(profit_row: pd.Series, board_name: str | None) -> FinancialSubtype:
    """优先用行业板块名；接口受限时用利润表收入结构兜底（更稳健）。"""
    name = board_name or ""
    if "保险" in name:
        return FinancialSubtype.INSURANCE
    if "银行" in name:
        return FinancialSubtype.BANK
    if "证券" in name or "券商" in name:
        return FinancialSubtype.BROKER

    base = _num(profit_row, "TOTAL_OPERATE_INCOME") or _num(profit_row, "OPERATE_INCOME") or 0.0
    premium = _num(profit_row, "EARNED_PREMIUM")
    interest = _num(profit_row, "INTEREST_INCOME")
    fee = _num(profit_row, "FEE_COMMISSION_INCOME")
    if base > 0:
        if premium and premium > 0.3 * base:
            return FinancialSubtype.INSURANCE
        if interest and interest > 0.3 * base:
            return FinancialSubtype.BANK
        if fee and fee > 0.5 * base:
            return FinancialSubtype.BROKER
    return FinancialSubtype.NONE


# --------------------------------------------------------------------------- #
# 组装
# --------------------------------------------------------------------------- #
def _build_period(date: str, prow, brow, crow, total_shares: float | None) -> FinancialPeriod:
    revenue = _num(prow, "TOTAL_OPERATE_INCOME") or _num(prow, "OPERATE_INCOME")
    net_profit = _num(prow, "PARENT_NETPROFIT") or _num(prow, "NETPROFIT")
    net_assets = _num(brow, "TOTAL_PARENT_EQUITY") if brow is not None else None

    bvps = (net_assets / total_shares) if (net_assets and total_shares) else None
    roe = (net_profit / net_assets) if (net_profit and net_assets) else None

    return FinancialPeriod(
        period=date[:4],
        revenue=revenue,
        net_profit=net_profit,
        net_profit_deducted=_num(prow, "DEDUCT_PARENT_NETPROFIT"),
        operating_profit=_num(prow, "OPERATE_PROFIT"),
        income_tax=_num(prow, "INCOME_TAX"),
        total_profit=_num(prow, "TOTAL_PROFIT"),
        operating_cash_flow=_num(crow, "NETCASH_OPERATE") if crow is not None else None,
        capex=_num(crow, "CONSTRUCT_LONG_ASSET") if crow is not None else None,
        total_assets=_num(brow, "TOTAL_ASSETS") if brow is not None else None,
        net_assets=net_assets,
        total_liabilities=_num(brow, "TOTAL_LIABILITIES") if brow is not None else None,
        interest_bearing_debt=_sum_fields(brow, _DEBT_FIELDS) if brow is not None else None,
        cash_and_equivalents=_num(brow, "MONETARYFUNDS") if brow is not None else None,
        accounts_receivable=_num(brow, "ACCOUNTS_RECE") if brow is not None else None,
        inventory=_num(brow, "INVENTORY") if brow is not None else None,
        goodwill=_num(brow, "GOODWILL") if brow is not None else None,
        eps=_num(prow, "BASIC_EPS"),
        bvps=bvps,
        roe=roe,
    )


def _build_market_and_history(value_df: pd.DataFrame) -> tuple[MarketSnapshot, ValuationHistory]:
    df = value_df.sort_values("数据日期")
    last = df.iloc[-1]
    market = MarketSnapshot(
        price=_num(last, "当日收盘价"),
        market_cap=_num(last, "总市值"),
        total_shares=_num(last, "总股本"),
        pe_ttm=_num(last, "PE(TTM)"),
        pb=_num(last, "市净率"),
    )
    pe = [v for v in pd.to_numeric(df["PE(TTM)"], errors="coerce").tolist()
          if v is not None and v == v and v > 0]
    pb = [v for v in pd.to_numeric(df["市净率"], errors="coerce").tolist()
          if v is not None and v == v and v > 0]
    history = ValuationHistory(pe_series=pe, pb_series=pb, years_covered=round(len(df) / 250.0, 1))
    return market, history


def fetch_company(code: str) -> CompanyData:
    """数据接入层入口：拉取并归一化一家 A 股的完整数据。"""
    plain, symbol = normalize_code(code)

    # 必需数据：缺任一 → 失败即报错（含退市/停牌/不存在）
    profit = _annual_index(_fetch_profit(symbol))
    balance = _annual_index(_fetch_balance(symbol))
    cashflow = _annual_index(_fetch_cashflow(symbol))
    value_df = _fetch_value(plain)
    if profit.empty:
        raise DataUnavailableError("annual_reports", f"{plain} 无年报数据（可能退市/停牌/不存在）")

    market, history = _build_market_and_history(value_df)
    name = str(profit.iloc[-1].get("SECURITY_NAME_ABBR", plain))

    board = _fetch_board(plain)
    subtype = classify(profit.iloc[-1], board)
    if board is None:
        derived = {
            FinancialSubtype.BANK: "银行",
            FinancialSubtype.INSURANCE: "保险",
            FinancialSubtype.BROKER: "证券",
            FinancialSubtype.NONE: "非金融实业",
        }[subtype]
        board = f"{derived}（按收入结构判定）"

    periods: list[FinancialPeriod] = []
    for date in profit.index[-_MAX_YEARS:]:
        prow = profit.loc[date]
        brow = balance.loc[date] if date in balance.index else None
        crow = cashflow.loc[date] if date in cashflow.index else None
        periods.append(_build_period(date, prow, brow, crow, market.total_shares))

    return CompanyData(
        code=plain,
        name=name,
        industry_board=board,
        financial_subtype=subtype,
        periods=periods,
        market=market,
        history=history,
        pledge_ratio=None,  # 详细质押接口按日且不稳定，best-effort 跳过；排雷中标注“未获取”
        data_source="akshare",
    )
