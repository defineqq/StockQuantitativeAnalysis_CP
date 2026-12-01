"""
横截面因子选股 · 参数对比
========================

同一段时间、同一份数据，跑多组参数，横向比较收益 / 回撤 / 夏普。

用法：
    python scripts/sweep_cross_section.py
    python scripts/sweep_cross_section.py --start 2025-12-01 --end 2026-11-30
    python scripts/sweep_cross_section.py --grid quick     # quick / full

结果同时打印到终端并写入 logs/sweep_results.json。
注意：在单一样本上调到最优很容易过拟合，务必再用别的年份复核（--start/--end 换一段）。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

GRIDS: dict[str, list[tuple[str, dict]]] = {
    "quick": [
        ("默认（单票满仓）", {}),
        ("持股 3 只", {"max_hold": 3}),
        ("持股 5 只", {"max_hold": 5}),
        ("持股 10 只", {"max_hold": 10}),
        ("大小盘自动切换", {"size_direction": "auto"}),
        ("持股 5 只 + 自动切换", {"max_hold": 5, "size_direction": "auto"}),
        ("4 月不空仓", {"skip_april": False}),
        ("持股 5 只 + 4月不空仓", {"max_hold": 5, "skip_april": False}),
    ],
    "full": [
        ("默认（单票满仓）", {}),
        ("持股 3 只", {"max_hold": 3}),
        ("持股 5 只", {"max_hold": 5}),
        ("持股 10 只", {"max_hold": 10}),
        ("大小盘自动切换", {"size_direction": "auto"}),
        ("只选大市值", {"size_direction": "large"}),
        ("持股 5 只 + 自动切换", {"max_hold": 5, "size_direction": "auto"}),
        ("4 月不空仓", {"skip_april": False}),
        ("持股 5 只 + 4月不空仓", {"max_hold": 5, "skip_april": False}),
        ("放宽候选 top_pct=0.2", {"top_pct": 0.2}),
        ("每组 2 只 + 持股 5 只", {"stock_num": 2, "max_hold": 5}),
        ("固定价格笼子 5~10 元", {"cage_mode": "fixed", "max_hold": 5}),
    ],
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2025-12-01")
    ap.add_argument("--end", default="2026-11-30")
    ap.add_argument("--cash", type=float, default=100_000)
    ap.add_argument("--grid", default="quick", choices=sorted(GRIDS))
    ap.add_argument("--out", default=str(ROOT / "logs" / "sweep_results.json"))
    args = ap.parse_args()

    from backtest import cross_section as cs

    rows = []
    for name, params in GRIDS[args.grid]:
        t0 = time.time()
        try:
            r = cs.run(start=args.start, end=args.end, initial_cash=args.cash, params=params)
            m = r["metrics"]
            rows.append({
                "name": name, "params": params,
                "cumulative_return": m.get("cumulative_return"),
                "annualized_return": m.get("annualized_return"),
                "max_drawdown": m.get("max_drawdown"),
                "sharpe": m.get("sharpe"),
                "benchmark_return": m.get("benchmark_return"),
                "trades": len(r["portfolio"].trades),
                "seconds": round(time.time() - t0, 1),
            })
            print("  ✓", name, flush=True)
        except Exception as e:  # noqa: BLE001
            rows.append({"name": name, "params": params, "error": f"{type(e).__name__}: {e}"})
            print("  ✗", name, "->", e, flush=True)

    ok = [r for r in rows if "cumulative_return" in r]
    ok.sort(key=lambda r: r["cumulative_return"], reverse=True)

    print(f"\n{'参数方案':<24}{'累计':>9}{'年化':>9}{'回撤':>9}{'夏普':>8}{'成交':>6}")
    print("-" * 66)
    for r in ok:
        print(f"{r['name']:<24}{r['cumulative_return']*100:>8.1f}%{r['annualized_return']*100:>8.1f}%"
              f"{r['max_drawdown']*100:>8.1f}%{r['sharpe']:>8.2f}{r['trades']:>6}")
    if ok:
        print(f"\n基准（中证500）：{ok[0]['benchmark_return']*100:.1f}%")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"period": [args.start, args.end], "rows": rows},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n已写入 {out}")


if __name__ == "__main__":
    main()
