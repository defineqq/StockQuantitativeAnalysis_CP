"""
小市值 AI 因子选股（移植自聚宽社区 wywy1995 / Bruce_Lee 版本）
============================================================

原策略：https://www.joinquant.com/post/40407

逻辑（与原版一一对应，函数名见括号）：
1. 股票池（eligible_codes）：全 A，剔除上市不满 375 天的次新股、科创板/北交所、ST
2. 5 组线性因子模型（FACTOR_GROUPS），每组：因子 × 系数求和 → 取前 10% → 要求 EPS > 0
   → 按流通市值排序（默认从小到大）→ 过滤停牌 / 开盘涨停 / 开盘跌停 / 价格笼子 → 取前 stock_num 只
3. 5 组结果去重合并，最终只持有前 max_hold 只（原版是 1 只，满仓单票）
4. 动态价格笼子（price_cage）：在最小市值的 500 只里把收盘价分成 10 个等宽区间，
   取股票数最少的连续两个区间作为可买价格范围
5. 调仓：每周第一个交易日开盘调仓；昨日涨停的持仓不卖，盘中涨停打开再卖
6. 每年 4 月（年报季）空仓

相对原版的修正：
    原版把"沪深300 vs 中证2000 比强弱决定选大/小市值"写在了动态笼子 return 之后，
    笼子计算成功时永远走不到 → 实际上永远选小市值。这里用参数 size_direction 显式控制：
      small = 原版的实际行为（默认，便于和聚宽结果对比）
      auto  = 原作者本意：上周沪深300 涨得多就选大市值，否则选小市值（中证2000 用国证2000 代替）
      large = 永远选大市值
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from strategies.base import StrategyKind, StrategyMeta, StrategyParam


# 原版的 5 组因子与回归系数（分数越高 = 预测未来收益越高）
FACTOR_GROUPS: list[tuple[str, list[str], list[float]]] = [
    ("ARBR-SGAI-NPtTORttm-RPps",
     ["ARBR", "SGAI", "net_profit_to_total_operate_revenue_ttm", "retained_profit_per_share"],
     [-2.3425, -694.7936, -170.0463, -1362.5762]),
    ("P1Y-TPtCR-VOL120",
     ["Price1Y", "total_profit_to_cost_ratio", "VOL120"],
     [-0.0647128120839873, -0.006385116279168804, -0.0029867925845833217]),
    ("PNF-TPtCR-ITR",
     ["price_no_fq", "total_profit_to_cost_ratio", "inventory_turnover_rate"],
     [-6.123355346008858e-05, -0.002579342458393642, -2.194257357346814e-06]),
    ("DtA-OCtORR-DAVOL20-PNF-SG",
     ["debt_to_assets", "operating_cost_to_operating_revenue_ratio", "DAVOL20", "price_no_fq", "sales_growth"],
     [0.04477354820057883, 0.021636407482421707, -0.01864268317469762,
      -0.0004678118383947827, 0.02884867440332058]),
    ("TVSTD6-CFpsttm-SR120-NONPttm",
     ["TVSTD6", "cashflow_per_share_ttm", "sharpe_ratio_120", "non_operating_net_profit_ttm"],
     [-5.394060941494863e-12, 4.6306072704138405e-05, -0.0030567075906980912, 1.4227113275455325e-12]),
]


# ================================================================ 纯函数（回测与实盘共用）


def limit_ratio(code: str, is_st: bool = False) -> float:
    if is_st:
        return 0.05
    if str(code).startswith(("300", "301", "688")):
        return 0.20
    return 0.10


def limit_prices(preclose: pd.Series, is_st: pd.Series | None = None) -> tuple[pd.Series, pd.Series]:
    """按 A 股规则算涨停价 / 跌停价（四舍五入到分）。"""
    st = is_st.reindex(preclose.index).fillna(0).astype(bool) if is_st is not None \
        else pd.Series(False, index=preclose.index)
    ratio = pd.Series([limit_ratio(c, s) for c, s in zip(preclose.index, st)], index=preclose.index)
    hl = (preclose * (1 + ratio) + 1e-9).round(2)
    ll = (preclose * (1 - ratio) + 1e-9).round(2)
    return hl, ll


def eligible_codes(basic: pd.DataFrame, codes: list[str], prev_date, is_st_today: pd.Series,
                   new_stock_days: int = 375) -> list[str]:
    """原版 get_stock_list 里的 initial_list：剔除次新、科创北交、ST。按代码排序。"""
    from data_layer.panel import is_kcbj
    prev_date = pd.Timestamp(prev_date)
    ipo = basic.set_index("code")["ipo_date"].reindex(codes)
    old_enough = (prev_date - ipo) >= pd.Timedelta(days=new_stock_days)
    st = is_st_today.reindex(codes).fillna(0).astype(bool)
    keep = [c for c in codes if old_enough.get(c, False) and not st.get(c, False) and not is_kcbj(c)]
    return sorted(keep)


def price_cage(prev_close: pd.Series, float_mcap: pd.Series, eligible: list[str],
               params: dict) -> dict:
    """
    动态价格笼子：取 eligible 前 cage_first_n 只（原版的 all_stocks[:2000]，按代码序）里
    流通市值最小的 cage_sample 只，把它们的昨收价分成 10 个等宽区间，
    选股票数最少的连续 2 个区间作为笼子。样本不足 100 只时回退到固定笼子。
    """
    if params.get("cage_mode", "dynamic") == "fixed":
        return {"low": float(params["low_price"]), "up": float(params["up_price"]), "mode": "fixed"}
    first_n = int(params.get("cage_first_n", 2000))
    pool = eligible[:first_n] if first_n > 0 else eligible
    mc = float_mcap.reindex(pool).dropna().sort_values()
    sample = mc.index[: int(params.get("cage_sample", 500))]
    prices = prev_close.reindex(sample).dropna().to_numpy()
    if len(prices) < 100:
        return {"low": float(params["low_price"]), "up": float(params["up_price"]),
                "mode": "fixed_fallback"}
    counts, edges = np.histogram(prices, bins=10)
    best_start, best_count = 0, counts[0] + counts[1]
    for i in range(1, 9):
        s = counts[i] + counts[i + 1]
        if s < best_count:
            best_count, best_start = s, i
    return {"low": float(edges[best_start]), "up": float(edges[best_start + 2]),
            "mode": "dynamic", "count": int(best_count)}


def size_direction(idx_large: pd.Series, idx_small: pd.Series, prev_date, mode: str = "small") -> dict:
    """大小盘方向。auto：最近 5 个交易日（含 prev_date）沪深300 涨幅 > 小盘指数 → 选大市值。"""
    if mode == "large":
        return {"prefer_large": True, "mode": mode}
    if mode != "auto":
        return {"prefer_large": False, "mode": "small"}
    try:
        a = idx_large.loc[:pd.Timestamp(prev_date)].tail(5)
        b = idx_small.loc[:pd.Timestamp(prev_date)].tail(5)
        r_large = float(a.iloc[-1] / a.iloc[0] - 1)
        r_small = float(b.iloc[-1] / b.iloc[0] - 1)
        return {"prefer_large": r_large > r_small, "mode": "auto",
                "r_large": r_large, "r_small": r_small}
    except Exception:
        return {"prefer_large": False, "mode": "auto_fallback"}


@dataclass
class MarketState:
    """调仓时刻（开盘）能看到的信息。"""
    open_px: pd.Series            # 今日开盘价（= 原版 9:30 的分钟收盘价）
    high_limit: pd.Series         # 今日涨停价
    low_limit: pd.Series          # 今日跌停价
    paused: pd.Series             # 今日是否停牌（bool）
    float_mcap: pd.Series         # 昨日流通市值
    holdings: list[str] = field(default_factory=list)


def _pick_from_score(score: pd.Series, base: pd.DataFrame, mkt: "MarketState",
                     cage: dict, prefer_large: bool, top_pct: float,
                     stock_num: int, holds: set[str]) -> tuple[list[str], dict]:
    """给定打分，走完「取前 top_pct → EPS>0 → 按市值排序 → 过滤 → 取 N 只」的流程。"""
    score = score.dropna()
    info: dict[str, Any] = {"valid": int(len(score)), "group": "model"}
    if score.empty:
        info["picks"] = []
        return [], info
    top = score.sort_values(ascending=False).index[: max(1, int(top_pct * len(score)))]
    eps = base["eps"].reindex(top) if "eps" in base.columns else pd.Series(np.nan, index=top)
    cand = [s for s in top if eps.get(s, np.nan) > 0]
    mc = mkt.float_mcap.reindex(cand)
    cand = mc.sort_values(ascending=not prefer_large, na_position="last").index.tolist()
    info["top"] = len(top)
    info["eps_pos"] = len(cand)

    out = []
    for s in cand:
        if bool(mkt.paused.get(s, True)):
            continue
        px = mkt.open_px.get(s, np.nan)
        if np.isnan(px):
            continue
        if s not in holds:
            if px >= mkt.high_limit.get(s, np.inf):
                continue
            if px <= mkt.low_limit.get(s, -np.inf):
                continue
            if not (cage["low"] <= px <= cage["up"]):
                continue
        out.append(s)
        if len(out) >= stock_num:
            break
    info["picks"] = out
    return out, info


def select_targets(fdf: pd.DataFrame, eligible: list[str], mkt: MarketState,
                   cage: dict, prefer_large: bool, params: dict) -> tuple[list[str], list[dict]]:
    """
    对应原版 get_stock_list。返回 (目标股票列表, 每组诊断信息)。
    fdf：行 = 股票，列 = 因子 + eps（截止昨日）。

    score_mode:
        fixed —— 原版 5 组固定系数（FACTOR_GROUPS）
        model —— 用 IC 筛选 + 滚动重训的权重（configs/factor_weights.json），
                 因子先做截面百分位 + 市值中性化再加权
    """
    top_pct = float(params.get("top_pct", 0.1))
    stock_num = int(params.get("stock_num", 1))
    holds = set(mkt.holdings)
    final: list[str] = []
    diag: list[dict] = []
    base = fdf.reindex(eligible)

    if params.get("score_mode") == "model":
        from strategies import factor_model as FM
        weights, _meta = FM.load_weights()
        facs = [f for f in weights.index if f in base.columns and f != "eps"]
        if not facs:
            diag.append({"group": "model", "valid": 0, "picks": [],
                         "error": "权重文件缺失或因子不匹配，回退到 fixed"})
        else:
            norm = FM.normalize_cross_section(
                base[facs],
                mkt.float_mcap if params.get("score_neutralize", True) else None,
                min_n=50)
            score = pd.Series(FM.score_from_weights(norm, weights), index=norm.index)
            out, info = _pick_from_score(score, base, mkt, cage, prefer_large,
                                         top_pct, stock_num, holds)
            info["factors"] = facs
            diag.append(info)
            final.extend(out)
            return final[: int(params.get("max_hold", 1))], diag

    for name, factors, coefs in FACTOR_GROUPS:
        df = base[factors].dropna()
        info: dict[str, Any] = {"group": name, "valid": int(len(df))}
        if df.empty:
            info["picks"] = []
            diag.append(info)
            continue
        score = sum(c * df[f] for f, c in zip(factors, coefs))
        top = score.sort_values(ascending=False).index[: int(top_pct * len(score))]
        eps = base["eps"].reindex(top) if "eps" in base.columns else pd.Series(np.nan, index=top)
        cand = [s for s in top if eps.get(s, np.nan) > 0]
        mc = mkt.float_mcap.reindex(cand)
        cand = mc.sort_values(ascending=not prefer_large, na_position="last").index.tolist()
        info["top"] = len(top)
        info["eps_pos"] = len(cand)

        out = []
        for s in cand:
            if bool(mkt.paused.get(s, True)):
                continue
            px = mkt.open_px.get(s, np.nan)
            if np.isnan(px):
                continue
            if s not in holds:
                if px >= mkt.high_limit.get(s, np.inf):
                    continue
                if px <= mkt.low_limit.get(s, -np.inf):
                    continue
                if not (cage["low"] <= px <= cage["up"]):
                    continue
            out.append(s)
            if len(out) >= stock_num:
                break
        info["picks"] = out
        diag.append(info)
        for s in out:
            if s not in final:
                final.append(s)
    return final[: int(params.get("max_hold", 1))], diag


# ================================================================ 注册到策略库


class SmallCapAIFactorStrategy:
    """横截面策略：没有 generate_signals，回测走 backtest/cross_section.py。"""

    cross_section = True
    meta = StrategyMeta(
        id="small_cap_ai_factor",
        name="小市值 AI 因子选股",
        kind=StrategyKind.CROSS_SECTION,
        category="多因子选股",
        description="全 A 五组线性因子模型打分 → 小市值 → 动态价格笼子；每周调仓，涨停不卖，4 月空仓。移植自聚宽社区。",
        long_description=__doc__ or "",
        tags=["小市值", "多因子", "周频", "聚宽移植"],
        params=[
            StrategyParam("max_hold", "最多持股数", "int", 5, 1, 10, 1,
                          help="原版为 1（满仓单票）；调大会从 5 组结果里依次取"),
            StrategyParam("stock_num", "每组取几只", "int", 1, 1, 10, 1),
            StrategyParam("top_pct", "因子分前百分比", "float", 0.1, 0.02, 0.5, 0.01,
                          help="每组因子分排名前多少比例进入候选"),
            StrategyParam("size_direction", "市值方向", "select", "auto",
                          choices=["small", "auto", "large"],
                          help="small=原版实际行为；auto=按沪深300/国证2000 上周强弱自动切换（修复原版失效的逻辑）"),
            StrategyParam("cage_mode", "价格笼子", "select", "dynamic", choices=["dynamic", "fixed"]),
            StrategyParam("low_price", "固定笼子下限(元)", "float", 5, 0, 100, 0.5),
            StrategyParam("up_price", "固定笼子上限(元)", "float", 10, 0, 500, 0.5),
            StrategyParam("skip_april", "4 月空仓", "select", True, choices=[True, False]),
            StrategyParam("hold_limit_up", "昨日涨停不卖", "select", True, choices=[True, False]),
            StrategyParam("new_stock_days", "次新股天数", "int", 375, 0, 1000, 1),
            StrategyParam("market_timing_ma", "指数均线择时（0=关闭）", "int", 60, 0, 250, 10,
                          help="小盘指数收盘跌破 N 日均线时清仓空仓，站回均线上方再恢复选股。"
                               "0 表示不做择时（原版行为）。小市值策略对风格切换极敏感，"
                               "这条风控能显著削掉最大回撤。"),
            StrategyParam("market_timing_index", "择时参考指数", "select", "399303",
                          choices=["399303", "000905", "000300"],
                          help="399303=国证2000（小盘）、000905=中证500、000300=沪深300"),
            StrategyParam("stop_loss_pct", "个股止损（0=关闭）", "float", 0.0, 0.0, 0.5, 0.01,
                          help="持仓收盘价相对买入成本跌超该比例即次日收盘卖出（跌停无法卖出时顺延）。"
                               "0.08 表示亏 8% 止损。满仓单票时建议 0.08~0.12。"),
            StrategyParam("score_mode", "打分模型", "select", "fixed",
                          choices=["fixed", "model"],
                          help="fixed=原版 5 组固定系数；model=IC 筛选 + 滚动重训权重"
                               "（configs/factor_weights.json）"),
            StrategyParam("score_neutralize", "model 模式中性化市值", "select", True,
                          choices=[True, False],
                          help="True 会剥离市值暴露（纯 alpha，但失去小市值收益）；"
                               "False 保留小市值倾斜。实测 False 更接近原版收益来源。"),
            StrategyParam("style_filter", "小盘风格过滤", "select", "off",
                          choices=["off", "small_ma20", "rs10", "rs_ma20", "rs10_and_rs60"],
                          help="只在「小盘相对强势」时持仓，弱势空仓等待。"
                               "small_ma20=国证2000 站上 20 日均线；"
                               "rs10=国证2000/沪深300 10 日相对强弱为正；"
                               "rs_ma20=相对强弱比值在 20 日均线上方；"
                               "rs10_and_rs60=短中期相对强弱同时为正（胜率最高）。"),
        ],
    )

    def default_params(self) -> dict[str, Any]:
        d = {p.name: p.default for p in self.meta.params}
        d.update({"cage_sample": 500, "cage_first_n": 2000})
        return d

    def merged_params(self, params: dict | None) -> dict[str, Any]:
        out = self.default_params()
        for k, v in (params or {}).items():
            if v is None:
                continue
            if k in ("skip_april", "hold_limit_up") and isinstance(v, str):
                v = v.lower() in ("1", "true", "yes")
            out[k] = v
        return out

    def generate_signals(self, *_a, **_k):
        raise NotImplementedError(
            "small_cap_ai_factor 是全市场横截面策略，请用「策略回测 → 因子选股」或 backtest.cross_section.run 回测")


def _register():
    from strategies.registry import registry
    registry.register(SmallCapAIFactorStrategy())  # type: ignore[arg-type]


_register()
