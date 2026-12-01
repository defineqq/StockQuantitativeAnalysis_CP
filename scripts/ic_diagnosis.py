"""
因子 IC 诊断
============

逐个因子计算 RankIC（因子值 vs 未来 N 日收益的秩相关），按年汇总，
用来回答：17 个因子里，哪几个在 2024–2026 还有预测力？

两种口径都会算：
    raw    —— 原始因子值（含市值等风格暴露）
    neut   —— 对 log(流通市值) 中性化后的残差
两者差异大，说明该因子的收益主要来自市值暴露，不是自身的 alpha。

用法：
    python scripts/ic_diagnosis.py                    # 周频、5 日持有
    python scripts/ic_diagnosis.py --step 5 --horizon 5 --out logs/ic_report.csv
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--step", type=int, default=5, help="采样间隔（交易日），5≈每周")
    ap.add_argument("--horizon", type=int, default=5, help="远期收益窗口（交易日）")
    ap.add_argument("--warmup", type=int, default=250, help="跳过前多少个交易日（长周期因子需要）")
    ap.add_argument("--out", default=str(ROOT / "logs" / "ic_report.csv"))
    args = ap.parse_args()

    import numpy as np
    import pandas as pd
    from data_layer import panel
    from strategies import factors as F
    from strategies import factor_model as FM

    t0 = time.time()
    print("载入数据 …", flush=True)
    w = panel.load_wide()
    close = w["close"]
    tradestatus = w["tradestatus"]
    fmc = w["float_mcap"]
    dates = close.index

    pf = F.compute_price_factors(w)
    fund = F.FundamentalStore(panel.load_fundamentals())
    print(f"  载入完成 {time.time() - t0:.0f}s，{close.shape[1]} 只股票，{len(dates)} 个交易日", flush=True)

    sample_dates = list(dates[args.warmup::args.step])
    fwd = FM.forward_returns(close, tradestatus, dates, horizon=args.horizon)

    raw_frames: dict = {}
    neut_frames: dict = {}
    for i, d in enumerate(sample_dates, 1):
        if d not in fwd.index:
            continue
        fdf = F.factor_frame(pf, fund, d)
        raw_frames[d] = fdf
        neut_frames[d] = FM.normalize_cross_section(fdf, fmc.loc[d], min_n=50)
        if i % 20 == 0:
            print(f"  截面 {i}/{len(sample_dates)}  {d.date()}", flush=True)

    print("计算 IC …", flush=True)
    ic_raw = FM.ic_table(raw_frames, fwd)
    ic_neut = FM.ic_table(neut_frames, fwd)

    s_raw = FM.summarize_ic(ic_raw)
    s_neut = FM.summarize_ic(ic_neut)
    if s_raw.empty:
        print("没有可用的 IC 数据"); return

    s_raw = s_raw.rename(columns={"mean": "ic_raw", "icir": "icir_raw", "winrate": "win_raw"})
    s_neut = s_neut.rename(columns={"mean": "ic_neut", "icir": "icir_neut", "winrate": "win_neut"})
    merged = s_raw.merge(
        s_neut[["year", "factor", "ic_neut", "icir_neut", "win_neut"]],
        on=["year", "factor"], how="outer")

    # 全期汇总（用于筛因子）
    allp = []
    for name, df_ in (("raw", ic_raw), ("neut", ic_neut)):
        g = df_.groupby("factor")["ic"]
        allp.append(pd.DataFrame({
            f"ic_{name}": g.mean(), f"icir_{name}": g.mean() / g.std().replace(0, np.nan),
            f"win_{name}": g.apply(lambda s: float((s > 0).mean())), "n": g.count()}))
    overall = pd.concat(allp, axis=1)

    # 判定：|IC| >= 0.02 且 ICIR >= 0.3 且 胜率 >= 55%
    def verdict(row):
        ic, icir, win = row["ic_neut"], row["icir_neut"], row["win_neut"]
        if not np.isfinite(ic):
            return "无数据"
        if abs(ic) >= 0.02 and abs(icir) >= 0.3 and max(win, 1 - win) >= 0.55:
            return "保留"
        if abs(ic) >= 0.01 and abs(icir) >= 0.15:
            return "观察"
        return "删除"

    overall["判定"] = overall.apply(verdict, axis=1)
    overall = overall.sort_values("ic_neut", key=lambda s: s.abs(), ascending=False)

    print("\n===== 全期汇总（按 |中性化 IC| 排序）=====")
    print(f"{'因子':<46}{'IC':>9}{'ICIR':>8}{'胜率':>8}{'IC(raw)':>10}  判定")
    print("-" * 96)
    for f, row in overall.iterrows():
        print(f"{f:<46}{row['ic_neut']:>9.4f}{row['icir_neut']:>8.2f}{row['win_neut']:>8.1%}"
              f"{row['ic_raw']:>10.4f}  {row['判定']}")

    print("\n===== 分年度 IC（中性化）=====")
    piv = merged.pivot_table(index="factor", columns="year", values="ic_neut")
    piv = piv.reindex(overall.index)
    print(piv.round(4).to_string())

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    merged.to_csv(out, index=False, encoding="utf-8-sig")
    overall.to_csv(out.with_name(out.stem + "_overall.csv"), encoding="utf-8-sig")
    summary = {
        "step": args.step, "horizon": args.horizon,
        "factors": {f: {"ic_neut": float(r["ic_neut"]), "icir_neut": float(r["icir_neut"]),
                        "win_neut": float(r["win_neut"]), "verdict": r["判定"]}
                    for f, r in overall.iterrows() if np.isfinite(r["ic_neut"])},
        "by_year": merged.to_dict(orient="records"),
    }
    out.with_suffix(".json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n已写入 {out} / {out.with_suffix('.json')}")


if __name__ == "__main__":
    main()
