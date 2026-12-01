"""
小盘风格强弱指标 · 筛选能力评测
==============================

目的：给「小市值 AI 因子」策略找一个开关 —— 只在小盘风格强势时持仓，
弱势时空仓等待。

做法（不跑完整回测，直接看指标的前瞻能力，几秒钟出结果）：
    1. 每个采样日，取流通市值最低的 30% 股票作为「小盘篮子」，算它们未来
       N 日的等权收益中位数（= 策略大致的选股环境）
    2. 对每个候选指标，按「信号开 / 信号关」把样本日分组
    3. 比较两组的前瞻收益：均值、胜率、t 值

    一个好的过滤指标应该满足：信号开的那组前瞻收益显著高于信号关的那组。

候选指标（都只用到当日及以前的数据）：
    rs5 / rs20 / rs60      国证2000 ÷ 沪深300 的相对强弱（N 日涨幅）
    rs_ma20 / rs_ma60      相对强弱比值是否在 N 日均线上方
    small_ma20/60          国证2000 自身是否在 N 日均线上方
    mid_ma60               中证500 是否在 60 日均线上方
    rs20_and_small_ma60    相对强弱 + 绝对趋势 同时成立
    rs10_and_rs60          短中期相对强弱同时成立

用法：
    python scripts/style_filter.py
    python scripts/style_filter.py --horizon 5 --step 5
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--horizon", type=int, default=5)
    ap.add_argument("--step", type=int, default=5)
    ap.add_argument("--warmup", type=int, default=250)
    ap.add_argument("--out", default=str(ROOT / "logs" / "style_filter.json"))
    args = ap.parse_args()

    import numpy as np
    import pandas as pd
    from data_layer import panel

    print("载入数据 …", flush=True)
    w = panel.load_wide(["close", "tradestatus", "float_mcap"])
    close, ts, fmc = w["close"], w["tradestatus"], w["float_mcap"]
    dates = close.index
    small_idx = panel.load_index("399303")
    large_idx = panel.load_index("000300")
    mid_idx = panel.load_index("000905")

    # ---------- 小盘篮子的前瞻收益
    cm = close / close.shift(1) - 1               # 日收益
    fwd = (1 + cm).rolling(args.horizon).apply(np.prod, raw=True).shift(-args.horizon) - 1
    mcap_pct = fmc.rank(axis=1, pct=True)
    in_small = (mcap_pct <= 0.30) & (ts.fillna(0) > 0)
    basket = fwd.where(in_small).median(axis=1)      # 每日：小盘篮子前瞻收益中位数

    # ---------- 指标
    rs = (small_idx / large_idx).dropna()
    sig = {}
    for n in (5, 10, 20, 60):
        sig[f"rs{n}"] = (rs / rs.shift(n) - 1) > 0
    for n in (20, 60):
        sig[f"rs_ma{n}"] = rs > rs.rolling(n).mean()
    for n in (20, 60):
        sig[f"small_ma{n}"] = small_idx > small_idx.rolling(n).mean()
    sig["mid_ma60"] = mid_idx > mid_idx.rolling(60).mean()
    sig["rs20_and_small_ma60"] = sig["rs20"] & sig["small_ma60"]
    sig["rs10_and_rs60"] = sig["rs10"] & sig["rs60"]
    sig["thin_rs_ma60"] = sig["rs_ma60"]        # 相对强弱在均线上方（常用口径）

    sample = list(dates[args.warmup::args.step])
    y = basket.reindex(sample).dropna()

    print(f"\n样本 {len(y)} 期，小盘篮子前瞻 {args.horizon} 日收益："
          f"均值 {y.mean():.4f}  中位 {y.median():.4f}", flush=True)
    print(f"\n{'指标':<24}{'开仓期数':>8}{'开仓均值':>10}{'关仓均值':>10}"
          f"{'差值':>9}{'开仓胜率':>9}{'关仓胜率':>9}{'t值':>7}")
    print("-" * 88)

    rows = []
    for name, s in sig.items():
        ss = s.reindex(y.index).ffill()
        on = y[ss.fillna(False).astype(bool)]
        off = y[~ss.fillna(False).astype(bool)]
        if len(on) < 10 or len(off) < 10:
            continue
        diff = on.mean() - off.mean()
        # Welch t
        se = np.sqrt(on.var(ddof=1) / len(on) + off.var(ddof=1) / len(off))
        t = diff / se if se > 0 else np.nan
        rows.append({"indicator": name, "n_on": len(on), "n_off": len(off),
                     "mean_on": float(on.mean()), "mean_off": float(off.mean()),
                     "diff": float(diff), "win_on": float((on > 0).mean()),
                     "win_off": float((off > 0).mean()), "t": float(t)})
        print(f"{name:<24}{len(on):>8}{on.mean():>10.4f}{off.mean():>10.4f}"
              f"{diff:>9.4f}{(on > 0).mean():>9.1%}{(off > 0).mean():>9.1%}{t:>7.2f}")

    rows.sort(key=lambda r: r["diff"], reverse=True)
    print("\n按「开仓-关仓」差值排序：")
    for r in rows[:5]:
        print(f"  {r['indicator']:<22} 差值 {r['diff']:+.4f}  t={r['t']:.2f}")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"horizon": args.horizon, "step": args.step,
                               "rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n已写入 {out}")


if __name__ == "__main__":
    main()
