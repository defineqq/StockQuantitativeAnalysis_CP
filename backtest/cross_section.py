"""
横截面选股回测引擎
==================

给「全市场打分 → 定期调仓」类策略用（目前是 small_cap_ai_factor）。
复用 paper_trade 的账户、费用、整手、快照和 backtest.metrics，但撮合时点按策略需要细化：

每个交易日 T：
    开盘（≈ 原版 9:30）
        - 4 月：清仓所有持仓（原版 14:30 清仓，这里用开盘价近似；4 月全月不开新仓）
        - 每周第一个交易日：用 T-1 收盘为止的数据选股 → 卖出不在目标里、且昨日没涨停的持仓
          → 按开盘价买入目标（现金在待买股票间平分）
    收盘（≈ 原版 14:00 检查）
        - 昨日涨停的持仓：今天收盘没封住涨停 → 按收盘价卖出

成交约束：
    - 停牌（tradestatus=0）不能买卖
    - 开盘价 >= 涨停价不能买；开盘价 <= 跌停价不能卖
    - 成交价 = 开盘/收盘价 ± 滑点；佣金万三（最低 5 元）+ 卖出印花税千一 + 沪市过户费
防未来函数：
    - 选股只用 T-1 及以前的价量；财报只用 notice_date <= T-1 的
    - 持仓市值每天用收盘价重估；除权除息用 preclose 调整持仓数量（分红按现金入账）
"""

from __future__ import annotations

import time
from typing import Callable

import numpy as np
import pandas as pd

from backtest.metrics import summarize
from data_layer import panel
from paper_trade import portfolio as pfolio
from paper_trade.broker import FeeConfig, _buy_fees, _is_sh, _round_lot, _sell_fees
from paper_trade.portfolio import Position, Trade
from strategies import factors as F
from strategies.cross_section import small_cap_ai as S


def _week_key(d: pd.Timestamp) -> tuple[int, int]:
    iso = d.isocalendar()
    return iso[0], iso[1]


def _apply_corporate_actions(port, prev_close: pd.Series, preclose: pd.Series):
    """
    除权除息：preclose（今日昨收基准价）≠ 昨日收盘 → 发生了送转或分红。
    按价格比例调整持仓股数和成本，等价于前复权，不会让净值出现假跌。
    """
    for sym, pos in list(port.positions.items()):
        pc, yc = preclose.get(sym, np.nan), prev_close.get(sym, np.nan)
        if not (np.isfinite(pc) and np.isfinite(yc)) or pc <= 0 or yc <= 0:
            continue
        ratio = yc / pc
        if abs(ratio - 1) < 1e-4:
            continue
        new_shares = int(round(pos.shares * ratio))
        if new_shares <= 0:
            continue
        pos.avg_cost = pos.avg_cost * pos.shares / new_shares
        pos.shares = new_shares
        pos.last_price = pc


def _sell(port, sym, price, date, reason, fee: FeeConfig) -> Trade | None:
    pos = port.positions.get(sym)
    if pos is None or pos.shares <= 0:
        return None
    px = price * (1 - fee.slippage)
    amount = pos.shares * px
    cost = _sell_fees(amount, _is_sh(sym), fee)
    port.cash += amount - cost
    t = Trade(date=date, symbol=sym, side="sell", shares=pos.shares, price=round(px, 3),
              amount=round(amount, 2), fee=round(cost, 2), reason=reason)
    del port.positions[sym]
    port.trades.append(t)
    return t


def _buy(port, sym, budget, price, date, reason, fee: FeeConfig) -> Trade | None:
    px = price * (1 + fee.slippage)
    budget = min(budget, port.cash)
    shares = _round_lot(int(budget * 0.998 / px))
    while shares >= 100:
        amount = shares * px
        cost = _buy_fees(amount, _is_sh(sym), fee)
        if amount + cost <= port.cash:
            break
        shares -= 100
    if shares < 100:
        return None
    amount = shares * px
    cost = _buy_fees(amount, _is_sh(sym), fee)
    port.cash -= amount + cost
    port.positions[sym] = Position(shares=shares, avg_cost=(amount + cost) / shares,
                                   open_date=date, last_price=price)
    t = Trade(date=date, symbol=sym, side="buy", shares=shares, price=round(px, 3),
              amount=round(amount, 2), fee=round(cost, 2), reason=reason)
    port.trades.append(t)
    return t


def run(strategy_id: str = "small_cap_ai_factor",
        start: str = "2024-01-01", end: str = "2024-12-31",
        initial_cash: float = 100_000.0,
        params: dict | None = None,
        fee_cfg: FeeConfig | None = None,
        benchmark: str = "000905",
        progress_cb: Callable[[int, int, str], None] | None = None,
        log: Callable[[str], None] | None = None) -> dict:
    from strategies.registry import bootstrap, registry
    bootstrap()
    strat = registry.get(strategy_id)
    if strat is None or not getattr(strat, "cross_section", False):
        raise ValueError(f"{strategy_id} 不是横截面策略")
    p = strat.merged_params(params)
    # 原版：滑点 0，佣金万三最低 5 元，印花税千一
    fee = fee_cfg or FeeConfig(slippage=0.0, transfer_fee=0.0)
    log = log or (lambda s: None)

    t0 = time.time()
    w = panel.load_wide()
    basic = panel.load_stock_basic()
    fund = F.FundamentalStore(panel.load_fundamentals())
    if fund.df.empty:
        log("⚠️ 没有财报数据，10 个财报因子全部为空，只有第 3 组以外的部分组可能选不出股")
    pf = F.compute_price_factors(w)
    log(f"数据载入 + 价量因子计算 {time.time() - t0:.1f}s，{w['close'].shape[1]} 只股票")

    dates = w["close"].index
    s_, e_ = pd.Timestamp(start), pd.Timestamp(end)
    run_days = dates[(dates >= s_) & (dates <= e_)]
    if len(run_days) == 0:
        raise RuntimeError(f"本地面板数据不覆盖 {start}~{end}（现有 {dates.min().date()}~{dates.max().date()}），请先同步数据")
    if dates.get_loc(run_days[0]) < 250:
        log("⚠️ 回测起点前不足 250 个交易日，Price1Y 等长周期因子前期会缺失")

    idx_large = panel.load_index("000300")
    idx_small = panel.load_index("399303")
    bench = panel.load_index(benchmark)

    # 指数均线择时：小盘指数跌破 N 日均线 → 空仓。0 表示关闭（原版行为）。
    timing_n = int(p.get("market_timing_ma", 0) or 0)
    risk_off_series = None
    if timing_n > 0:
        ref_idx = panel.load_index(str(p.get("market_timing_index", "399303")))
        if ref_idx.empty:
            log(f"⚠️ 择时参考指数 {p.get('market_timing_index')} 缺失，择时未生效")
        else:
            ma = ref_idx.rolling(timing_n, min_periods=timing_n).mean()
            risk_off_series = (ref_idx < ma).reindex(dates, method="ffill").fillna(False).astype(bool)
            log(f"择时开启：{p.get('market_timing_index')} 跌破 {timing_n} 日均线即空仓")

    # 小盘风格过滤：只在「小盘相对强势」时持仓，弱势空仓等待。
    # 指标来自 scripts/style_filter.py 的评测（按前瞻收益分组检验）。
    style = str(p.get("style_filter", "off") or "off")
    style_on_series = None
    if style != "off":
        si = panel.load_index("399303")      # 国证2000（小盘）
        li = panel.load_index("000300")      # 沪深300（大盘）
        if si.empty or li.empty:
            log("⚠️ 风格指数缺失，style_filter 未生效")
        else:
            rs = (si / li).dropna()
            sig = None
            if style == "small_ma20":
                sig = si > si.rolling(20).mean()
            elif style == "rs10":
                sig = (rs / rs.shift(10) - 1) > 0
            elif style == "rs_ma20":
                sig = rs > rs.rolling(20).mean()
            elif style == "rs10_and_rs60":
                sig = ((rs / rs.shift(10) - 1) > 0) & ((rs / rs.shift(60) - 1) > 0)
            if sig is not None:
                style_on_series = sig.reindex(dates, method="ffill").fillna(False).astype(bool)
                log(f"风格过滤开启：{style}（信号关闭时清仓等待）")
            else:
                log(f"⚠️ 未知 style_filter={style}，忽略")

    port = pfolio.Portfolio.new(account_id="backtest_cs", initial_cash=initial_cash)
    codes_all = list(w["close"].columns)
    yesterday_hl: list[str] = []
    last_week = None
    rebalance_log: list[dict] = []
    # 个股止损：收盘触发，次日开盘卖出（避免用当日收盘价成交的乐观假设）
    stop_pct = float(p.get("stop_loss_pct", 0) or 0)
    stop_pending: set[str] = set()

    for i, d in enumerate(run_days, 1):
        date_s = d.strftime("%Y-%m-%d")
        loc = dates.get_loc(d)
        prev = dates[loc - 1] if loc > 0 else None

        op = w["open"].loc[d]
        cl = w["close"].loc[d]
        pc = w["preclose"].loc[d]
        paused = (w["tradestatus"].loc[d].fillna(0) == 0) | op.isna() | (op <= 0)
        st_today = w["isST"].loc[d]
        hl, ll = S.limit_prices(pc, st_today)

        if prev is not None:
            _apply_corporate_actions(port, w["close"].loc[prev], pc)

        in_april = d.month == 4 and bool(p.get("skip_april", True))
        risk_off = bool(risk_off_series.loc[d]) if risk_off_series is not None else False
        style_off = bool(style_on_series is not None and not style_on_series.loc[d])
        week = _week_key(d)
        is_rebalance_day = week != last_week
        last_week = week

        # ---- 开盘：执行昨日触发止损的持仓（停牌/跌停卖不掉就顺延）
        stopped_today: set[str] = set()
        if stop_pending:
            for sym in list(stop_pending):
                pos = port.positions.get(sym)
                if pos is None:
                    stop_pending.discard(sym)
                    continue
                if paused.get(sym, True) or not (op.get(sym, 0) > ll.get(sym, 0)):
                    continue
                cost = pos.avg_cost
                if _sell(port, sym, float(op[sym]), date_s,
                         f"止损（成本 {cost:.2f}，亏超 {stop_pct * 100:.0f}%）", fee):
                    stopped_today.add(sym)
                    stop_pending.discard(sym)

        # ---- 空仓：4 月年报季 / 指数跌破均线 / 小盘风格走弱
        if in_april or risk_off or style_off:
            if in_april:
                reason = "4 月年报季空仓"
            elif risk_off:
                reason = f"{p.get('market_timing_index', '399303')} 跌破 {timing_n} 日均线·空仓"
            else:
                reason = f"小盘风格走弱（{style}）·空仓等待"
            for sym in list(port.positions):
                if not paused.get(sym, True) and op.get(sym, 0) > ll.get(sym, 0):
                    _sell(port, sym, float(op[sym]), date_s, reason, fee)

        # ---- 周度调仓（开盘）
        elif is_rebalance_day and prev is not None:
            elig = S.eligible_codes(basic, codes_all, prev, st_today, int(p["new_stock_days"]))
            fdf = F.factor_frame(pf, fund, prev)
            prev_close = w["close"].loc[prev]
            fmc = w["float_mcap"].loc[prev]
            cage = S.price_cage(prev_close, fmc, elig, p)
            size = S.size_direction(idx_large, idx_small, prev, p.get("size_direction", "small"))
            mkt = S.MarketState(open_px=op, high_limit=hl, low_limit=ll, paused=paused,
                                float_mcap=fmc, holdings=list(port.positions))
            targets, diag = S.select_targets(fdf, elig, mkt, cage, size["prefer_large"], p)
            # 当天刚止损的票不再买回，避免「止损→当天又买回」的假交易
            if stopped_today:
                targets = [s for s in targets if s not in stopped_today]

            sells, buys = [], []
            for sym in list(port.positions):
                if sym in targets:
                    continue
                if p.get("hold_limit_up", True) and sym in yesterday_hl:
                    continue
                if paused.get(sym, True) or op.get(sym, 0) <= ll.get(sym, 0):
                    continue
                if _sell(port, sym, float(op[sym]), date_s, "调仓卖出", fee):
                    sells.append(sym)
            to_buy = [s for s in targets if s not in port.positions]
            slots = len(targets) - len(port.positions)
            if slots > 0 and to_buy:
                budget = port.cash / slots
                for sym in to_buy:
                    if len(port.positions) >= len(targets):
                        break
                    if _buy(port, sym, budget, float(op[sym]), date_s,
                            f"因子选股（{'大' if size['prefer_large'] else '小'}市值，笼子 {cage['low']:.2f}~{cage['up']:.2f}）", fee):
                        buys.append(sym)
            rebalance_log.append({"date": date_s, "targets": targets, "buys": buys, "sells": sells,
                                  "cage": cage, "size": size, "eligible": len(elig),
                                  "groups": [{k: v for k, v in g.items()} for g in diag]})

        # ---- 收盘：昨日涨停的持仓，今天没封住就卖（≈ 原版 14:00 检查）
        if p.get("hold_limit_up", True) and not in_april:
            for sym in [s for s in yesterday_hl if s in port.positions]:
                if paused.get(sym, True):
                    continue
                c = cl.get(sym, np.nan)
                if np.isfinite(c) and c < hl.get(sym, np.inf) and c > ll.get(sym, -np.inf):
                    _sell(port, sym, float(c), date_s, "涨停打开卖出", fee)

        # ---- 收盘：记录触发止损的持仓（次日开盘卖出）
        if stop_pct > 0:
            for sym, pos in port.positions.items():
                c = cl.get(sym, np.nan)
                if not np.isfinite(c) or c <= 0 or pos.avg_cost <= 0:
                    continue
                if c <= pos.avg_cost * (1 - stop_pct):
                    stop_pending.add(sym)

        # ---- 收盘：估值 + 记录今日涨停的持仓
        for sym, pos in port.positions.items():
            c = cl.get(sym, np.nan)
            if np.isfinite(c) and c > 0:
                pos.last_price = float(c)
        yesterday_hl = [s for s in port.positions
                        if np.isfinite(cl.get(s, np.nan)) and cl[s] >= hl.get(s, np.inf)]
        port.take_snapshot(date_s)

        if progress_cb:
            progress_cb(i, len(run_days), date_s)

    snapshots = pd.DataFrame([{
        "date": s.date, "cash": s.cash, "positions_value": s.positions_value,
        "total": s.total, "pnl_pct": s.pnl_pct, "n_positions": s.n_positions,
    } for s in port.daily_snapshots])
    metrics = summarize(snapshots)

    bench_curve = None
    if not bench.empty:
        b = bench.reindex(run_days).ffill()
        if b.notna().any():
            b = b / b.dropna().iloc[0] * initial_cash
            bench_curve = [None if pd.isna(v) else float(v) for v in b.to_numpy()]
            metrics["benchmark_return"] = float(b.dropna().iloc[-1] / initial_cash - 1)

    log(f"回测完成 {time.time() - t0:.1f}s，成交 {len(port.trades)} 笔")
    return {"portfolio": port, "snapshots": snapshots, "metrics": metrics,
            "benchmark": bench_curve, "benchmark_code": benchmark,
            "rebalances": rebalance_log, "params": p}
