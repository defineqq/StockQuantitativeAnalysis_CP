"""横截面因子选股：因子计算、时点对齐、选股流程、回测引擎（全部用合成数据，不联网）。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from strategies import factors as F
from strategies.cross_section import small_cap_ai as S


# ---------------------------------------------------------------- 价量因子

def _wide(n_days=300, codes=("000001", "000002")):
    idx = pd.bdate_range("2023-01-02", periods=n_days)
    rng = np.random.default_rng(0)
    close = pd.DataFrame(10 * np.cumprod(1 + rng.normal(0, 0.01, (n_days, len(codes))), axis=0),
                         index=idx, columns=list(codes))
    pre = close.shift(1).fillna(close.iloc[0])
    w = {
        "open": pre * 1.001, "high": close * 1.01, "low": close * 0.99, "close": close,
        "preclose": pre, "amount": close * 1e6, "turn": pd.DataFrame(2.0, index=idx, columns=list(codes)),
    }
    return w


def test_price_factors_shapes_and_definitions():
    w = _wide()
    pf = F.compute_price_factors(w)
    assert set(pf) == set(F.PRICE_FACTORS)
    last = w["close"].index[-1]
    # 换手率恒为 2% → VOL120=2，DAVOL20=1
    assert pf["VOL120"].loc[last].tolist() == pytest.approx([2.0, 2.0])
    assert pf["DAVOL20"].loc[last].tolist() == pytest.approx([1.0, 1.0])
    # price_no_fq 就是收盘价
    assert pf["price_no_fq"].loc[last].equals(w["close"].loc[last])
    # TVSTD6 = 最近 6 日成交额标准差
    expect = w["amount"].iloc[-6:].std()
    assert pf["TVSTD6"].loc[last].tolist() == pytest.approx(expect.tolist())
    # 前 100 天 VOL120 应为空（min_periods）
    assert pf["VOL120"].iloc[50].isna().all()


def test_price1y_uses_adjusted_chain_not_raw_price():
    """除权日 preclose 下调，收盘价“腰斩”但复权收益为 0，Price1Y 不应因此暴跌。"""
    idx = pd.bdate_range("2023-01-02", periods=300)
    close = pd.Series(10.0, index=idx)
    close.iloc[200:] = 5.0                           # 10 送 10
    pre = close.shift(1).fillna(10.0)
    pre.iloc[200] = 5.0                              # 交易所给的除权参考价
    w = {k: pd.DataFrame({"A": v}) for k, v in {
        "open": close, "high": close, "low": close, "close": close,
        "preclose": pre, "amount": close * 0 + 1e6, "turn": close * 0 + 1}.items()}
    pf = F.compute_price_factors(w)
    assert pf["Price1Y"]["A"].iloc[-1] == pytest.approx(0.0, abs=1e-9)


# ---------------------------------------------------------------- 财报时点对齐

def _fund_rows():
    rows = []
    # 两年的季度累计数据，营收每季 100，净利润每季 10
    for y in (2022, 2023):
        for q, md, n in [(1, "03-31", f"{y}-04-25"), (2, "06-30", f"{y}-08-20"),
                         (3, "09-30", f"{y}-10-25"), (4, "12-31", f"{y + 1}-04-20")]:
            rows.append({
                "code": "000001", "report_date": pd.Timestamp(f"{y}-{md}"), "notice_date": pd.Timestamp(n),
                "TOTAL_OPERATE_INCOME": 100.0 * q * (1.2 if y == 2023 else 1.0),
                "TOTAL_OPERATE_COST": 80.0 * q, "OPERATE_COST": 60.0 * q,
                "SALE_EXPENSE": 5.0 * q, "MANAGE_EXPENSE": 5.0 * q,
                "TOTAL_PROFIT": 12.0 * q, "NETPROFIT": 10.0 * q,
                "NONBUSINESS_INCOME": 1.0 * q, "NONBUSINESS_EXPENSE": 0.5 * q, "CCE_ADD": 3.0 * q,
                "TOTAL_ASSETS": 1000.0, "TOTAL_LIABILITIES": 400.0, "INVENTORY": 50.0,
                "UNASSIGN_RPOFIT": 200.0, "SHARE_CAPITAL": 100.0, "BASIC_EPS": 0.1 * q,
            })
    return pd.DataFrame(rows)


def test_fundamentals_respect_notice_date():
    st = F.FundamentalStore(_fund_rows())
    # 2023-04-21：2022 年报（4-20 公告）已出，2023 一季报（4-25）还没出
    f = st.factors_at("2023-04-21").loc["000001"]
    assert f["eps"] == pytest.approx(0.4)          # 年报 EPS
    # 2023-04-26：一季报已出 → TTM 营收 = 120 + 400 − 100 = 420
    f2 = st.factors_at("2023-04-26").loc["000001"]
    assert f2["eps"] == pytest.approx(0.1)
    assert f2["net_profit_to_total_operate_revenue_ttm"] == pytest.approx(40 / 420)
    assert f2["debt_to_assets"] == pytest.approx(0.4)
    assert f2["retained_profit_per_share"] == pytest.approx(2.0)
    assert f2["non_operating_net_profit_ttm"] == pytest.approx(2.0)
    assert f2["operating_cost_to_operating_revenue_ratio"] == pytest.approx(240 / 420)


def test_fundamentals_before_any_notice_is_empty():
    st = F.FundamentalStore(_fund_rows())
    assert st.factors_at("2022-01-10").empty


# ---------------------------------------------------------------- 规则函数

def test_limit_prices():
    pc = pd.Series({"000001": 10.0, "300001": 10.0, "600001": 10.0})
    st = pd.Series({"000001": 0, "300001": 0, "600001": 1})
    hl, ll = S.limit_prices(pc, st)
    assert hl.to_dict() == {"000001": 11.0, "300001": 12.0, "600001": 10.5}
    assert ll.to_dict() == {"000001": 9.0, "300001": 8.0, "600001": 9.5}


def test_price_cage_picks_sparsest_two_bins():
    rng = np.random.default_rng(1)
    codes = [f"{i:06d}" for i in range(300)]
    # 大部分在 3–6 元，少数在 15–20 元
    prices = np.r_[rng.uniform(3, 6, 280), rng.uniform(15, 20, 20)]
    close = pd.Series(prices, index=codes)
    mcap = pd.Series(np.arange(300, dtype=float), index=codes)
    cage = S.price_cage(close, mcap, codes, {"low_price": 5, "up_price": 10, "cage_sample": 500})
    assert cage["mode"] == "dynamic"
    assert cage["low"] > 6  # 稀疏区间在 3–6 元之外
    # 样本不足 100 → 回退固定笼子
    small = S.price_cage(close.iloc[:50], mcap.iloc[:50], codes[:50],
                         {"low_price": 5, "up_price": 10, "cage_sample": 500})
    assert small == {"low": 5.0, "up": 10.0, "mode": "fixed_fallback"}


def test_size_direction_modes():
    idx = pd.bdate_range("2024-01-01", periods=10)
    large = pd.Series(np.linspace(100, 110, 10), index=idx)
    small = pd.Series(np.linspace(100, 101, 10), index=idx)
    assert S.size_direction(large, small, idx[-1], "small")["prefer_large"] is False
    assert S.size_direction(large, small, idx[-1], "auto")["prefer_large"] is True
    assert S.size_direction(small, large, idx[-1], "auto")["prefer_large"] is False


def test_select_targets_filters_and_orders_by_mcap():
    codes = [f"00000{i}" for i in range(10)]
    # 让第 2 组（Price1Y/TPtCR/VOL120 全负系数）有效，其余组缺数据
    fdf = pd.DataFrame({
        "Price1Y": np.linspace(-0.5, 0.5, 10), "total_profit_to_cost_ratio": 0.1, "VOL120": 1.0,
        "eps": [0.1] * 9 + [-0.1],
    }, index=codes)
    for c in F.ALL_FACTORS:
        if c not in fdf:
            fdf[c] = np.nan
    mkt = S.MarketState(
        open_px=pd.Series(8.0, index=codes), high_limit=pd.Series(9.0, index=codes),
        low_limit=pd.Series(7.0, index=codes), paused=pd.Series(False, index=codes),
        float_mcap=pd.Series(np.arange(10, 0, -1, dtype=float), index=codes))
    params = {"top_pct": 0.5, "stock_num": 1, "max_hold": 1}
    t, diag = S.select_targets(fdf, codes, mkt, {"low": 5, "up": 10}, False, params)
    # 分数最高的 5 只是 Price1Y 最小的 000000–000004；其中流通市值最小的是 000004
    assert t == ["000004"]
    assert diag[1]["picks"] == ["000004"]
    # 开盘涨停 → 跳过，选次小市值
    mkt.open_px["000004"] = 9.0
    t, _ = S.select_targets(fdf, codes, mkt, {"low": 5, "up": 10}, False, params)
    assert t == ["000003"]
    # 选大市值
    t, _ = S.select_targets(fdf, codes, mkt, {"low": 5, "up": 10}, True, params)
    assert t == ["000000"]


# ---------------------------------------------------------------- 回测引擎（假面板）

@pytest.fixture
def fake_panel(monkeypatch):
    from data_layer import panel
    idx = pd.bdate_range("2023-01-02", "2024-06-28")
    codes = [f"{i:06d}" for i in range(1, 41)]  # 主板代码
    rng = np.random.default_rng(7)
    rets = rng.normal(0.0005, 0.02, (len(idx), len(codes)))
    close = pd.DataFrame(8 * np.cumprod(1 + rets, axis=0), index=idx, columns=codes).round(2)
    pre = close.shift(1).fillna(close.iloc[0])
    w = {
        "open": pre.copy(), "high": close * 1.02, "low": close * 0.98, "close": close, "preclose": pre,
        "amount": close * 1e7, "turn": pd.DataFrame(rng.uniform(1, 5, close.shape), index=idx, columns=codes),
        "tradestatus": pd.DataFrame(1.0, index=idx, columns=codes),
        "isST": pd.DataFrame(0.0, index=idx, columns=codes),
        "float_mcap": pd.DataFrame(np.tile(np.arange(1, 41) * 1e8, (len(idx), 1)), index=idx, columns=codes),
    }
    basic = pd.DataFrame({"code": codes, "name": codes, "ipo_date": pd.Timestamp("2010-01-01"),
                          "out_date": pd.NaT})
    fund = []
    for c in codes:
        for rd, nd in [("2022-12-31", "2023-03-30"), ("2023-03-31", "2023-04-28"),
                       ("2023-06-30", "2023-08-28"), ("2023-09-30", "2023-10-28"),
                       ("2023-12-31", "2024-03-30"), ("2024-03-31", "2024-04-28")]:
            fund.append({"code": c, "report_date": pd.Timestamp(rd), "notice_date": pd.Timestamp(nd),
                         "TOTAL_OPERATE_INCOME": 100.0, "TOTAL_OPERATE_COST": 80.0, "OPERATE_COST": 60.0,
                         "TOTAL_PROFIT": 15.0 + int(c) % 7, "NETPROFIT": 10.0, "BASIC_EPS": 0.2,
                         "TOTAL_ASSETS": 1000.0, "TOTAL_LIABILITIES": 300.0, "INVENTORY": 40.0,
                         "UNASSIGN_RPOFIT": 100.0, "SHARE_CAPITAL": 100.0, "CCE_ADD": 1.0})
    monkeypatch.setattr(panel, "load_wide", lambda fields=None: w)
    monkeypatch.setattr(panel, "load_stock_basic", lambda: basic)
    monkeypatch.setattr(panel, "load_fundamentals", lambda: pd.DataFrame(fund))
    monkeypatch.setattr(panel, "load_index", lambda code: close.mean(axis=1))
    return w


def test_cross_section_backtest_runs_and_respects_april(fake_panel):
    from backtest import cross_section as CS
    res = CS.run(start="2024-01-02", end="2024-06-28", initial_cash=100_000,
                 params={"cage_mode": "fixed", "low_price": 0, "up_price": 1000})
    snaps = res["snapshots"]
    assert len(snaps) > 100
    assert res["rebalances"], "应至少调仓一次"
    trades = res["portfolio"].trades
    assert any(t.side == "buy" for t in trades)
    # 单票模式：任何时候最多 1 只
    assert snaps["n_positions"].max() <= 1
    # 4 月全月空仓，且不在 4 月买入
    april = snaps[pd.to_datetime(snaps["date"]).dt.month == 4]
    assert (april["n_positions"].iloc[1:] == 0).all()
    assert not any(t.side == "buy" and t.date[5:7] == "04" for t in trades)
    assert res["benchmark"] is not None and len(res["benchmark"]) == len(snaps)
    # 净值守恒：现金 + 持仓 = total
    last = snaps.iloc[-1]
    assert last["cash"] + last["positions_value"] == pytest.approx(last["total"])


def test_cross_section_buys_at_open_on_week_start(fake_panel):
    from backtest import cross_section as CS
    res = CS.run(start="2024-01-02", end="2024-02-29", initial_cash=100_000,
                 params={"cage_mode": "fixed", "low_price": 0, "up_price": 1000, "max_hold": 3})
    for t in res["portfolio"].trades:
        if t.side == "buy" and t.reason.startswith("因子选股"):
            d = pd.Timestamp(t.date)
            prev_days = [x for x in fake_panel["close"].index if x < d]
            # 买入日一定是该自然周的第一个交易日
            assert not prev_days or prev_days[-1].isocalendar()[1] != d.isocalendar()[1]
            assert t.price == pytest.approx(fake_panel["open"].loc[d, t.symbol], rel=1e-3)
    assert res["snapshots"]["n_positions"].max() <= 3


def test_live_plan_rebalance_uses_same_selection(fake_panel):
    from datetime import datetime
    from execution.cross_section_live import plan_rebalance, plan_intraday_exits
    from strategies.registry import bootstrap, registry
    bootstrap()
    strat = registry.get("small_cap_ai_factor")
    params = strat.merged_params({"cage_mode": "fixed", "low_price": 0, "up_price": 1000})
    today = datetime(2024, 6, 3)
    prices = fake_panel["open"].loc["2024-06-03"].to_dict()
    plan = plan_rebalance(strat, params, ["000040"], prices, today=today)
    assert len(plan["targets"]) == 1
    assert plan["buy"] == plan["targets"]
    assert "000040" in plan["sell"] or plan["targets"] == ["000040"]
    # 4 月：全部卖出、不买
    apr = plan_rebalance(strat, params, ["000040"], prices, today=datetime(2024, 4, 8))
    assert apr["sell"] == ["000040"] and apr["buy"] == []
    assert plan_intraday_exits(params, ["000040"], prices, datetime(2024, 4, 8, 10)) == [("000040", "4 月年报季空仓")]
    # 数据过旧 → 不调仓
    stale = plan_rebalance(strat, params, [], prices, today=datetime(2024, 9, 2))
    assert stale["targets"] == [] and "同步" in stale["note"]


def test_registry_exposes_cross_section_kind():
    from strategies.registry import bootstrap, registry
    bootstrap()
    s = registry.get("small_cap_ai_factor")
    assert s is not None and s.meta.kind.value == "cross_section"
    with pytest.raises(NotImplementedError):
        s.generate_signals(None, {})
