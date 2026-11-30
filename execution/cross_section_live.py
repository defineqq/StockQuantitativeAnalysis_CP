"""
横截面因子选股的实时调仓计划（execution/runner.py 调用）
======================================================

和回测共用 strategies/cross_section/small_cap_ai.py 里的纯函数，保证"回测里怎么选，实盘就怎么选"：
    - 因子：本地面板数据截至最近一个已收盘交易日（需每天收盘后同步）
    - 开盘信息：实时快照里的最新价（≈ 原版 9:30 分钟线收盘价）、涨跌停价
"""

from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd


def _snapshot_series(prices: dict[str, float]) -> pd.Series:
    return pd.Series(prices, dtype="float64")


def plan_rebalance(strat, params: dict, holdings: list[str], prices: dict[str, float],
                   today: datetime | None = None) -> dict:
    from data_layer import panel
    from strategies import factors as F
    from strategies.cross_section import small_cap_ai as S

    today = pd.Timestamp((today or datetime.now()).date())
    if today.month == 4 and params.get("skip_april", True):
        return {"targets": [], "sell": list(holdings), "buy": [], "cage": None,
                "note": "4 月年报季空仓"}

    w = panel.load_wide()
    dates = w["close"].index
    prev = dates[dates < today]
    if len(prev) == 0:
        return {"targets": [], "sell": [], "buy": [], "cage": None, "note": "本地面板数据为空"}
    prev = prev[-1]
    if (today - prev).days > 7:
        return {"targets": [], "sell": [], "buy": [], "cage": None,
                "note": f"本地面板数据只到 {prev.date()}，请先同步数据，本周不调仓"}

    basic = panel.load_stock_basic()
    pf = F.compute_price_factors(w)
    fund = F.FundamentalStore(panel.load_fundamentals())
    fdf = F.factor_frame(pf, fund, prev)

    prev_close = w["close"].loc[prev]
    st = w["isST"].loc[prev]
    hl, ll = S.limit_prices(prev_close, st)           # 今日涨跌停价 = 昨收 × (1 ± 幅度)
    live = _snapshot_series(prices)
    codes = list(w["close"].columns)
    open_px = live.reindex(codes)
    paused = open_px.isna() | (open_px <= 0)

    elig = S.eligible_codes(basic, codes, prev, st, int(params.get("new_stock_days", 375)))
    fmc = w["float_mcap"].loc[prev]
    cage = S.price_cage(prev_close, fmc, elig, params)
    size = S.size_direction(panel.load_index("000300"), panel.load_index("399303"), prev,
                            params.get("size_direction", "small"))
    mkt = S.MarketState(open_px=open_px, high_limit=hl, low_limit=ll, paused=paused,
                        float_mcap=fmc, holdings=holdings)
    targets, _ = S.select_targets(fdf, elig, mkt, cage, size["prefer_large"], params)

    hl_prev, _ = S.limit_prices(w["preclose"].loc[prev], st)   # 昨日的涨停价
    yesterday_hl = [s for s in holdings
                    if np.isfinite(prev_close.get(s, np.nan)) and prev_close[s] >= hl_prev.get(s, np.inf)]
    sell = [s for s in holdings if s not in targets
            and not (params.get("hold_limit_up", True) and s in yesterday_hl)]
    buy = [s for s in targets if s not in holdings]
    return {"targets": targets, "sell": sell, "buy": buy, "cage": cage,
            "note": f"{'大' if size['prefer_large'] else '小'}市值 · 数据截至 {prev.date()}"}


def plan_intraday_exits(params: dict, holdings: list[str], prices: dict[str, float],
                        now: datetime | None = None) -> list[tuple[str, str]]:
    """14:00 之后：昨日涨停、今天涨停已打开的持仓 → 卖出；4 月 → 清仓。"""
    now = now or datetime.now()
    if not holdings:
        return []
    if now.month == 4 and params.get("skip_april", True):
        return [(s, "4 月年报季空仓") for s in holdings if s in prices]
    if not params.get("hold_limit_up", True) or now.hour < 14:
        return []
    try:
        from data_layer import panel
        from strategies.cross_section import small_cap_ai as S
        w = panel.load_wide(["close", "preclose", "isST"])
        dates = w["close"].index
        prev = dates[dates < pd.Timestamp(now.date())][-1]
        pc_prev = w["preclose"].loc[prev]
        st = w["isST"].loc[prev]
        hl_prev, _ = S.limit_prices(pc_prev.reindex(holdings), st)
        hl_today, _ = S.limit_prices(w["close"].loc[prev].reindex(holdings), st)
    except Exception:
        return []
    out = []
    for s in holdings:
        c_prev = w["close"].loc[prev].get(s, np.nan)
        if not (np.isfinite(c_prev) and c_prev >= hl_prev.get(s, np.inf)):
            continue
        px = prices.get(s)
        if px and px < hl_today.get(s, np.inf):
            out.append((s, "涨停打开卖出"))
    return out
