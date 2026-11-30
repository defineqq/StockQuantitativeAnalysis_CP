"""
聚宽（jqfactor）因子的本地实现
==============================

为了把聚宽社区的「小市值 AI 因子选股」策略移植进来，这里用本地面板数据
（data_layer/panel.py）重新实现它用到的 17 个因子。

两类因子：
1. 价量因子（7 个）：直接从不复权日线 + 换手率 + 成交额算，整张宽表（日期 × 代码）一次向量化。
2. 财报因子（10 个）：按「公告日」做时点对齐 —— 在截止日 cutoff 只使用 notice_date <= cutoff
   的财报，等价于聚宽的 avoid_future_data。TTM = 本期累计 + 上年年报 − 上年同期累计。

与聚宽的差异（无法 100% 一致，回测结果会有偏差）：
    - 聚宽的部分因子有内部的去极值/口径处理，未公开；这里按聚宽因子文档的定义实现
    - 换手率单位按百分数（1.5 表示 1.5%）
    - 银行/券商/保险的报表结构不同，相关因子为空，会被 dropna 剔除（聚宽同样大多为空）
"""

from __future__ import annotations

import numpy as np
import pandas as pd


# ================================================================ 价量因子

PRICE_FACTORS = ["ARBR", "Price1Y", "VOL120", "DAVOL20", "TVSTD6",
                 "sharpe_ratio_120", "price_no_fq"]

FUNDAMENTAL_FACTORS = [
    "SGAI", "net_profit_to_total_operate_revenue_ttm", "retained_profit_per_share",
    "total_profit_to_cost_ratio", "inventory_turnover_rate", "debt_to_assets",
    "operating_cost_to_operating_revenue_ratio", "sales_growth",
    "cashflow_per_share_ttm", "non_operating_net_profit_ttm",
]

ALL_FACTORS = PRICE_FACTORS + FUNDAMENTAL_FACTORS

RISK_FREE = 0.04  # 夏普率的无风险利率（年化），与聚宽一致


def daily_return(close: pd.DataFrame, preclose: pd.DataFrame) -> pd.DataFrame:
    """复权日收益：close / preclose − 1。除权日的 preclose 已是除权价，所以天然复权。"""
    with np.errstate(divide="ignore", invalid="ignore"):
        r = close / preclose - 1.0
    return r.where(preclose > 0)


def compute_price_factors(w: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """
    输入宽表：open/high/low/close/preclose/amount/turn
    输出：因子名 → 宽表（日期 × 代码）。第 t 行只用到 t 日及以前的数据。
    """
    o, h, l, c, pc = (w[k].astype("float64") for k in ("open", "high", "low", "close", "preclose"))
    amount = w["amount"].astype("float64")
    turn = w["turn"].astype("float64")
    r = daily_return(c, pc)

    out: dict[str, pd.DataFrame] = {}

    # 复权价格指数（链式累乘），用于 Price1Y
    adj = (1.0 + r.fillna(0.0)).cumprod()
    adj = adj.where(c.notna())
    out["Price1Y"] = adj / adj.rolling(250, min_periods=200).mean() - 1.0

    out["VOL120"] = turn.rolling(120, min_periods=100).mean()
    vol20 = turn.rolling(20, min_periods=15).mean()
    with np.errstate(divide="ignore", invalid="ignore"):
        out["DAVOL20"] = vol20 / out["VOL120"].replace(0, np.nan)
    out["TVSTD6"] = amount.rolling(6, min_periods=6).std()

    mean_r = r.rolling(120, min_periods=100).mean()
    std_r = r.rolling(120, min_periods=100).std()
    with np.errstate(divide="ignore", invalid="ignore"):
        out["sharpe_ratio_120"] = (mean_r * 250 - RISK_FREE) / (std_r * np.sqrt(250)).replace(0, np.nan)

    # ARBR = AR − BR（26 日）
    ar_up = (h - o).rolling(26, min_periods=20).sum()
    ar_dn = (o - l).rolling(26, min_periods=20).sum()
    br_up = (h - pc).clip(lower=0).rolling(26, min_periods=20).sum()
    br_dn = (pc - l).clip(lower=0).rolling(26, min_periods=20).sum()
    with np.errstate(divide="ignore", invalid="ignore"):
        ar = ar_up / ar_dn.replace(0, np.nan) * 100
        br = br_up / br_dn.replace(0, np.nan) * 100
    out["ARBR"] = ar - br

    out["price_no_fq"] = c
    return out


# ================================================================ 财报因子

_FLOW_COLS = ["TOTAL_OPERATE_INCOME", "TOTAL_OPERATE_COST", "OPERATE_COST", "SALE_EXPENSE",
              "MANAGE_EXPENSE", "TOTAL_PROFIT", "NETPROFIT", "NONBUSINESS_INCOME",
              "NONBUSINESS_EXPENSE", "CCE_ADD"]
_STOCK_COLS = ["TOTAL_ASSETS", "TOTAL_LIABILITIES", "INVENTORY", "UNASSIGN_RPOFIT", "SHARE_CAPITAL"]
_ZERO_FILL = ["NONBUSINESS_INCOME", "NONBUSINESS_EXPENSE", "SALE_EXPENSE", "MANAGE_EXPENSE"]


def _prev_year(d: pd.Series) -> pd.Series:
    return d - pd.DateOffset(years=1)


def _year_end(d: pd.Series, years_back: int) -> pd.Series:
    return pd.to_datetime((d.dt.year - years_back).astype(str) + "-12-31")


class FundamentalStore:
    """把财报长表整理成 (code, report_date) 索引，按截止日取时点数据。"""

    def __init__(self, fund: pd.DataFrame):
        if fund is None or fund.empty:
            self.df = pd.DataFrame()
            return
        df = fund.copy()
        for c in _FLOW_COLS + _STOCK_COLS + ["BASIC_EPS"]:
            if c not in df.columns:
                df[c] = np.nan
        for c in _ZERO_FILL:
            df[c] = df[c].fillna(0.0)
        df["report_date"] = pd.to_datetime(df["report_date"])
        df["notice_date"] = pd.to_datetime(df["notice_date"])
        self.df = df.dropna(subset=["notice_date"]).set_index(["code", "report_date"]).sort_index()

    def available(self, cutoff) -> pd.DataFrame:
        if self.df.empty:
            return self.df
        return self.df[self.df["notice_date"] <= pd.Timestamp(cutoff)]

    @staticmethod
    def _lookup(avail: pd.DataFrame, codes: pd.Index, dates: pd.Series, col: str) -> np.ndarray:
        idx = pd.MultiIndex.from_arrays([codes, pd.DatetimeIndex(dates)])
        return avail[col].reindex(idx).to_numpy(dtype="float64")

    def _ttm(self, avail, codes, rdate: pd.Series, col: str) -> np.ndarray:
        cur = self._lookup(avail, codes, rdate, col)
        is_q4 = (rdate.dt.month == 12).to_numpy()
        annual = self._lookup(avail, codes, _year_end(rdate, 1), col)
        same_q = self._lookup(avail, codes, _prev_year(rdate), col)
        return np.where(is_q4, cur, cur + annual - same_q)

    def factors_at(self, cutoff) -> pd.DataFrame:
        """截止日 cutoff（含）已公告的最新财报 → 10 个财报因子 + eps。index = code。"""
        avail = self.available(cutoff)
        if avail.empty:
            return pd.DataFrame(columns=FUNDAMENTAL_FACTORS + ["eps"])
        latest = avail.reset_index().groupby("code")["report_date"].max()
        codes = latest.index
        rd = latest.reset_index(drop=True)
        rd.index = codes

        def get(col, dates=None):
            return self._lookup(avail, codes, rd if dates is None else dates, col)

        def ttm(col, dates=None):
            return self._ttm(avail, codes, rd if dates is None else dates, col)

        rev = ttm("TOTAL_OPERATE_INCOME")
        with np.errstate(divide="ignore", invalid="ignore"):
            sga_ratio = (ttm("SALE_EXPENSE") + ttm("MANAGE_EXPENSE")) / rev
            rd_prev = _prev_year(rd)
            rev_prev = ttm("TOTAL_OPERATE_INCOME", rd_prev)
            sga_prev = (ttm("SALE_EXPENSE", rd_prev) + ttm("MANAGE_EXPENSE", rd_prev)) / rev_prev

            inv_now, inv_prev = get("INVENTORY"), get("INVENTORY", rd_prev)
            avg_inv = np.where(np.isnan(inv_prev), inv_now, (inv_now + inv_prev) / 2)
            share = get("SHARE_CAPITAL")

            out = pd.DataFrame(index=codes)
            out["SGAI"] = sga_ratio / sga_prev
            out["net_profit_to_total_operate_revenue_ttm"] = ttm("NETPROFIT") / rev
            out["retained_profit_per_share"] = get("UNASSIGN_RPOFIT") / share
            out["total_profit_to_cost_ratio"] = ttm("TOTAL_PROFIT") / ttm("TOTAL_OPERATE_COST")
            out["inventory_turnover_rate"] = ttm("OPERATE_COST") / avg_inv
            out["debt_to_assets"] = get("TOTAL_LIABILITIES") / get("TOTAL_ASSETS")
            out["operating_cost_to_operating_revenue_ratio"] = ttm("OPERATE_COST") / rev
            out["cashflow_per_share_ttm"] = ttm("CCE_ADD") / share
            out["non_operating_net_profit_ttm"] = ttm("NONBUSINESS_INCOME") - ttm("NONBUSINESS_EXPENSE")
            out["sales_growth"] = self._sales_growth(avail, codes, rd)
            out["eps"] = get("BASIC_EPS")
        return out.replace([np.inf, -np.inf], np.nan)

    def _sales_growth(self, avail, codes, rd: pd.Series) -> np.ndarray:
        """5 年营业收入增长率：最近 5 个已公告年报营收对 [1..5] 回归的斜率 / 平均营收。"""
        # 最近一份已公告年报所在年份：本期是年报则为本年，否则为上一年
        last_year_back = np.where(rd.dt.month == 12, 0, 1)
        ys = []
        for k in range(5):
            dates = pd.to_datetime((rd.dt.year - last_year_back - k).astype(str) + "-12-31")
            ys.append(self._lookup(avail, codes, dates, "TOTAL_OPERATE_INCOME"))
        y = np.vstack(ys[::-1]).T                      # 列：从早到晚
        x = np.arange(1, 6, dtype="float64")
        xc = x - x.mean()
        with np.errstate(divide="ignore", invalid="ignore"):
            slope = ((y - y.mean(axis=1, keepdims=True)) * xc).sum(axis=1) / (xc ** 2).sum()
            g = slope / np.abs(y.mean(axis=1))
        g[np.isnan(y).any(axis=1)] = np.nan
        return g


def factor_frame(price_factors: dict[str, pd.DataFrame], fund_store: FundamentalStore,
                 as_of, codes: list[str] | None = None) -> pd.DataFrame:
    """拼出截止日 as_of 的全部因子（行 = 股票）。价量因子取 as_of 当天那一行。"""
    as_of = pd.Timestamp(as_of)
    cols = {}
    for name, w in price_factors.items():
        if as_of in w.index:
            cols[name] = w.loc[as_of]
        else:
            sub = w.loc[:as_of]
            cols[name] = sub.iloc[-1] if len(sub) else pd.Series(dtype="float64")
    df = pd.DataFrame(cols)
    fdf = fund_store.factors_at(as_of)
    df = df.join(fdf, how="left")
    if codes is not None:
        df = df.reindex(codes)
    return df
