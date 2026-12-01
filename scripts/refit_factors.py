"""
因子滚动重训
============

用 IC 诊断筛出的有效因子，做 Fama-MacBeth 滚动窗口重训，产出组合权重，
并输出样本外（walk-forward）检验结果。

流程：
    1. 每个采样日：因子截面百分位化 + 对 log 流通市值中性化
    2. 每个采样日：截面回归 fwd_ret ~ Σ β × 因子 → 得到每期系数
    3. 滚动平均过去 window 期系数（shift(1)，当期不参与）→ 当期权重
    4. 用当期权重组分，检查组合分与未来收益的 IC（样本外）
    5. 用全部历史拟合最终权重，写入 configs/factor_weights.json

用法：
    python scripts/refit_factors.py
    python scripts/refit_factors.py --window 12 --horizon 5 --factors TVSTD6,Price1Y,...
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# IC 诊断筛出的默认因子集（见 /api 或 logs/ic_report.json）
DEFAULT_FACTORS = ["TVSTD6", "Price1Y", "sharpe_ratio_120", "DAVOL20",
                   "VOL120", "price_no_fq", "ARBR"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--window", type=int, default=12, help="滚动窗口（期数，周频时 12≈3个月）")
    ap.add_argument("--horizon", type=int, default=5, help="远期收益窗口（交易日）")
    ap.add_argument("--step", type=int, default=5, help="采样间隔（交易日）")
    ap.add_argument("--warmup", type=int, default=250)
    ap.add_argument("--factors", default=",".join(DEFAULT_FACTORS))
    ap.add_argument("--out", default=str(ROOT / "configs" / "factor_weights.json"))
    ap.add_argument("--report", default=str(ROOT / "logs" / "refit_report.json"))
    args = ap.parse_args()

    import numpy as np
    import pandas as pd
    from data_layer import panel
    from strategies import factors as F
    from strategies import factor_model as FM

    facs = [f.strip() for f in args.factors.split(",") if f.strip()]
    t0 = time.time()
    print("载入数据 …", flush=True)
    w = panel.load_wide()
    close, tradestatus, fmc = w["close"], w["tradestatus"], w["float_mcap"]
    dates = close.index
    pf = F.compute_price_factors(w)
    fund = F.FundamentalStore(panel.load_fundamentals())
    print(f"  {time.time() - t0:.0f}s，{close.shape[1]} 只股票", flush=True)

    sample = list(dates[args.warmup::args.step])
    fwd = FM.forward_returns(close, tradestatus, dates, horizon=args.horizon)

    frames: dict = {}
    for i, d in enumerate(sample, 1):
        if d not in fwd.index:
            continue
        fdf = F.factor_frame(pf, fund, d)
        frames[d] = FM.normalize_cross_section(fdf[facs], fmc.loc[d], min_n=50)
        if i % 25 == 0:
            print(f"  截面 {i}/{len(sample)}", flush=True)

    print("Fama-MacBeth 截面回归 …", flush=True)
    fm = FM.fama_macbeth(frames, fwd, factors=facs, min_n=200)
    if fm.empty:
        raise SystemExit("回归无结果，检查数据覆盖")
    print(f"  得到 {len(fm)} 期系数", flush=True)

    roll = FM.rolling_weights(fm, window=args.window)

    # ---- 样本外检验：用 t-1 及以前的权重给 t 期打分
    oos = []
    for d in roll.index:
        wt = roll.loc[d].dropna()
        if wt.empty or d not in frames:
            continue
        score = FM.score_from_weights(frames[d], wt)
        y = fwd.loc[d] if d in fwd.index else None
        if y is None:
            continue
        ic = FM._spearman(score, y.reindex(score.index))
        if np.isfinite(ic):
            oos.append({"date": d, "ic": ic})
    oos_df = pd.DataFrame(oos)

    print(f"\n===== 样本外组合分 IC（window={args.window}）=====")
    if oos_df.empty:
        print("  无有效样本")
    else:
        oos_df["year"] = pd.to_datetime(oos_df["date"]).dt.year
        print(f"  全期: IC 均值 {oos_df['ic'].mean():.4f}  胜率 {(oos_df['ic'] > 0).mean():.1%}  n={len(oos_df)}")
        for y, g in oos_df.groupby("year"):
            print(f"  {y}: IC 均值 {g['ic'].mean():.4f}  胜率 {(g['ic'] > 0).mean():.1%}  n={len(g)}")

    # ---- 最终权重：用截至今的全部期数拟合（实盘部署用）
    final = fm.mean().dropna()
    final = final / final.abs().sum() if final.abs().sum() > 0 else final
    print("\n===== 最终权重（归一化）=====")
    for f, v in final.sort_values(key=lambda s: s.abs(), ascending=False).items():
        print(f"  {f:<34}{v:>+8.4f}")

    path = FM.save_weights(final, Path(args.out), meta={
        "window": args.window, "horizon": args.horizon, "step": args.step,
        "warmup": args.warmup, "factors": facs,
        "periods": len(fm),
        "period_range": [str(fm.index.min().date()), str(fm.index.max().date())],
        "oos_ic_mean": float(oos_df["ic"].mean()) if not oos_df.empty else None,
        "normalized": "L1",
    })
    print(f"\n权重已写入 {path}")

    rep = Path(args.report)
    rep.parent.mkdir(parents=True, exist_ok=True)
    oos_rows = []
    if not oos_df.empty:
        for r in oos_df.to_dict(orient="records"):
            d = r["date"]
            oos_rows.append({"date": str(d.date() if hasattr(d, "date") else d), "ic": float(r["ic"])})
    rep.write_text(json.dumps({
        "window": args.window, "horizon": args.horizon, "factors": facs,
        "weights": {k: float(v) for k, v in final.items()},
        "oos": oos_rows,
        "fm_periods": len(fm),
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"报告已写入 {rep}")


if __name__ == "__main__":
    main()
