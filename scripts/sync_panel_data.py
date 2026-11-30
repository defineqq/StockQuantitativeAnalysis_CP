"""
同步横截面选股所需的全市场数据
==============================

用法：
    python scripts/sync_panel_data.py                          # 默认：日线近 3 年 + 财报 2018 年起
    python scripts/sync_panel_data.py --start 2022-01-01 --workers 8
    python scripts/sync_panel_data.py --fund-only              # 只更新财报

首次全量较慢（全 A 约 4800 只，20–30 分钟），之后增量很快。建议每个交易日收盘后跑一次。
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default=(date.today() - timedelta(days=365 * 3)).strftime("%Y-%m-%d"))
    ap.add_argument("--end", default=date.today().strftime("%Y-%m-%d"))
    ap.add_argument("--fund-start-year", type=int, default=2018)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--fund-only", action="store_true")
    ap.add_argument("--daily-only", action="store_true")
    ap.add_argument("--shard", default=None, help="i/N：只同步第 i 份（0 起），用于多个独立进程并行；不建宽表")
    ap.add_argument("--build-only", action="store_true", help="只把已下载的日线拼成宽表")
    args = ap.parse_args()

    from data_layer import panel

    t0 = time.time()
    if args.build_only:
        print("宽表:", panel.build_wide())
        print("状态:", panel.status())
        return
    if args.shard:
        i, n = (int(x) for x in args.shard.split("/"))
        panel.sync_stock_basic()
        codes = panel.universe_codes(args.start, args.end)[i::n]
        last = [0.0]

        def prog_s(d, tot):
            if time.time() - last[0] > 15 or d == tot:
                last[0] = time.time()
                print(f"  shard {i}/{n} 日线 {d}/{tot}  已用 {time.time() - t0:.0f}s", flush=True)

        rep = panel.sync_daily(args.start, args.end, codes=codes, workers=1, progress=prog_s, build=False)
        print(f"[shard {i}/{n}] 完成 {rep.done}/{rep.total}，错误 {len(rep.errors)}", flush=True)
        for e in rep.errors[:5]:
            print("   ", e)
        return
    if not args.daily_only:
        print(f"[财报] {args.fund_start_year} 年起 …", flush=True)
        rep = panel.sync_fundamentals(
            args.fund_start_year,
            progress=lambda d, n: print(f"  财报 {d}/{n}", flush=True) if d % 12 == 0 or d == n else None)
        print(f"[财报] 完成，错误 {len(rep.errors)} 个", flush=True)
        for e in rep.errors[:10]:
            print("   ", e)

    if not args.fund_only:
        last = [0.0]

        def prog(d, n):
            if time.time() - last[0] > 10 or d == n:
                last[0] = time.time()
                print(f"  日线 {d}/{n}  已用 {time.time() - t0:.0f}s", flush=True)

        print(f"[日线] {args.start} → {args.end}，{args.workers} 进程 …", flush=True)
        rep = panel.sync_daily(args.start, args.end, workers=args.workers, progress=prog)
        print(f"[日线] 完成 {rep.done}/{rep.total}，新增 {rep.added_rows} 行，错误 {len(rep.errors)} 个", flush=True)
        for e in rep.errors[:10]:
            print("   ", e)

    print("状态:", panel.status())
    print(f"总耗时 {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
