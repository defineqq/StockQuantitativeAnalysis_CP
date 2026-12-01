"""
全市场面板数据（横截面因子选股用）
==================================

和 market.daily() 的区别：
    market.daily() 面向"单只股票、按需拉取"，适合技术指标策略；
    panel 面向"全 A 每天一个横截面"，需要把几千只股票的日线一次性落到本地。

数据源：
    - 日线（不复权，含 preclose / 换手率 / 停牌 / ST 标记）：baostock
      * 免注册、无限流，支持历史退市股（避免幸存者偏差）
      * 每只股票一个 parquet：${DATA_DIR}/panel/daily/{code}.parquet，增量同步
    - 指数日线：baostock（沪深300 / 中证500 / 国证2000）
    - 财报（资产负债表 / 利润表 / 现金流量表）：东方财富数据中心按"报告期"批量接口
      * 一次请求拿全市场一个报告期，带 NOTICE_DATE（公告日）→ 用于防未来函数对齐
      * ${DATA_DIR}/panel/fundamentals/{table}_{YYYYMMDD}.parquet

同步完成后会额外生成"宽表"（日期 × 代码）缓存，回测时一次读入，不用打开几千个小文件。

口径说明：
    - 价格一律不复权；需要复权收益时用 close / preclose 链式计算（除权日 preclose 已调整），
      这样不依赖"未来的复权因子"，也就没有前复权带来的未来函数。
    - 流通市值 = close × volume / (turn / 100)，即用换手率反推流通股本，无需额外数据。
"""

from __future__ import annotations

import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Iterable

import numpy as np
import pandas as pd


# ---------------------------------------------------------------- 路径

def panel_dir() -> Path:
    root = Path(os.environ.get("DATA_DIR", "./data"))
    if not root.is_absolute():
        # 统一落在项目根下，避免受 cwd 影响
        root = Path(__file__).resolve().parents[1] / root
    p = root.resolve() / "panel"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _daily_dir() -> Path:
    p = panel_dir() / "daily"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _index_dir() -> Path:
    p = panel_dir() / "index"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _fund_dir() -> Path:
    p = panel_dir() / "fundamentals"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _wide_dir() -> Path:
    p = panel_dir() / "wide"
    p.mkdir(parents=True, exist_ok=True)
    return p


DAILY_FIELDS = ["open", "high", "low", "close", "preclose", "volume", "amount",
                "turn", "tradestatus", "isST"]
WIDE_FIELDS = ["open", "high", "low", "close", "preclose", "amount", "turn",
               "tradestatus", "isST", "float_mcap"]

INDEX_CODES = {
    "000300": "sh.000300",   # 沪深300
    "000905": "sh.000905",   # 中证500
    "399303": "sz.399303",   # 国证2000（baostock 没有中证2000，用它作小盘代表）
}


# ---------------------------------------------------------------- 代码规则

def to_bs_code(code: str) -> str:
    code = str(code).zfill(6)
    return ("sh." if code.startswith(("6", "9")) else "sz.") + code


def from_bs_code(bs_code: str) -> str:
    return bs_code.split(".")[-1]


def is_kcbj(code: str) -> bool:
    """科创板（68）/ 北交所（4、8、92）。原策略直接排除。"""
    code = str(code).zfill(6)
    return code.startswith(("68", "4", "8", "92"))


# ---------------------------------------------------------------- baostock 封装

def _bs_rows(rs) -> pd.DataFrame:
    rows = []
    while rs.error_code == "0" and rs.next():
        rows.append(rs.get_row_data())
    return pd.DataFrame(rows, columns=rs.fields)


class _BsSession:
    """baostock 是进程级全局连接；同一进程内复用一次登录。"""
    _logged_in = False

    @classmethod
    def ensure(cls):
        import baostock as bs
        if not cls._logged_in:
            import contextlib, io
            with contextlib.redirect_stdout(io.StringIO()):
                lg = bs.login()
            if lg.error_code != "0":
                raise RuntimeError(f"baostock 登录失败: {lg.error_msg}")
            cls._logged_in = True
        return bs


def sync_stock_basic(force: bool = False, max_age_hours: float = 24) -> pd.DataFrame:
    """A 股基础信息（含已退市）：code, name, ipo_date, out_date。"""
    path = panel_dir() / "stock_basic.parquet"
    if path.exists() and not force:
        age_h = (time.time() - path.stat().st_mtime) / 3600
        if age_h < max_age_hours:
            return pd.read_parquet(path)
    bs = _BsSession.ensure()
    df = _bs_rows(bs.query_stock_basic())
    df = df[df["type"] == "1"].copy()  # 1 = 股票
    out = pd.DataFrame({
        "code": df["code"].map(from_bs_code),
        "name": df["code_name"],
        "ipo_date": pd.to_datetime(df["ipoDate"], errors="coerce"),
        "out_date": pd.to_datetime(df["outDate"].replace("", None), errors="coerce"),
    }).reset_index(drop=True)
    out.to_parquet(path)
    return out


def load_stock_basic() -> pd.DataFrame:
    path = panel_dir() / "stock_basic.parquet"
    if not path.exists():
        return sync_stock_basic()
    return pd.read_parquet(path)


def _fetch_daily_em(code: str, start: str, end: str) -> pd.DataFrame:
    """
    东方财富不复权日线。返回列与 baostock 对齐（date, open…, preclose, turn, tradestatus, isST）。
    关键：preclose = 收盘 − 涨跌额。东财的涨跌额已按交易所除权参考价计算，
    所以除权日的 preclose 是调整后的基准价，用它算收益不会有假跌。
    """
    import akshare as ak
    raw = ak.stock_zh_a_hist_em(symbol=code, period="daily",
                                start_date=start.replace("-", ""),
                                end_date=end.replace("-", ""), adjust="")
    if raw is None or raw.empty:
        return pd.DataFrame(columns=["date"] + DAILY_FIELDS)
    df = pd.DataFrame({
        "date": pd.to_datetime(raw["日期"]),
        "open": raw["开盘"], "high": raw["最高"], "low": raw["最低"], "close": raw["收盘"],
        "volume": raw["成交量"], "amount": raw["成交额"],
        "turn": raw.get("换手率", np.nan),
    })
    df["preclose"] = df["close"] - raw["涨跌额"] if "涨跌额" in raw else df["close"].shift(1)
    df["tradestatus"] = np.where(df["volume"].fillna(0) > 0, 1, 0)
    df["isST"] = 0  # 快照里再补 ST 标记；日线不区分
    for c in DAILY_FIELDS:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.sort_values("date").reset_index(drop=True)


def _fetch_daily_tx(code: str, start: str, end: str) -> pd.DataFrame:
    """腾讯日线兜底（没有涨跌额，preclose 用前一日收盘近似）。"""
    import akshare as ak
    raw = ak.stock_zh_a_hist_tx(symbol=to_bs_code(code).replace(".", ""),
                                start_date=start.replace("-", ""),
                                end_date=end.replace("-", ""), adjust="")
    if raw is None or raw.empty:
        return pd.DataFrame(columns=["date"] + DAILY_FIELDS)
    df = pd.DataFrame({
        "date": pd.to_datetime(raw["date"]),
        "open": raw["open"], "high": raw["high"], "low": raw["low"], "close": raw["close"],
        "volume": raw["volume"], "amount": raw["amount"],
        "turn": raw["turnover"] * 100 if "turnover" in raw else np.nan,
    })
    df["preclose"] = df["close"].shift(1)
    df["tradestatus"] = np.where(df["volume"].fillna(0) > 0, 1, 0)
    df["isST"] = 0
    for c in DAILY_FIELDS:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.sort_values("date").reset_index(drop=True)


def _fetch_daily_bs(bs_code: str, start: str, end: str) -> pd.DataFrame:
    bs = _BsSession.ensure()
    fields = "date,open,high,low,close,preclose,volume,amount,turn,tradestatus,isST"
    for attempt in range(3):
        rs = bs.query_history_k_data_plus(bs_code, fields, start_date=start, end_date=end,
                                          frequency="d", adjustflag="3")
        if rs.error_code == "0":
            df = _bs_rows(rs)
            break
        time.sleep(1 + attempt)
        _BsSession._logged_in = False
        bs = _BsSession.ensure()
    else:
        raise RuntimeError(f"baostock 拉取失败 {bs_code}: {rs.error_msg}")
    if df.empty:
        return df
    df["date"] = pd.to_datetime(df["date"])
    for c in DAILY_FIELDS:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df[["date"] + DAILY_FIELDS]


def _sync_one(code: str, start: str, end: str, is_index: bool = False) -> tuple[str, int, str]:
    """同步一只股票/指数到本地 parquet（增量）。返回 (code, 新增行数, 错误信息)。"""
    try:
        if is_index:
            path = _index_dir() / f"{code}.parquet"
        else:
            path = _daily_dir() / f"{code}.parquet"

        old = None
        fetch_start = start
        if path.exists():
            old = pd.read_parquet(path)
            if not old.empty:
                first, last = old["date"].min(), old["date"].max()
                if first <= pd.Timestamp(start) + pd.Timedelta(days=10):
                    if last >= pd.Timestamp(end):
                        return code, 0, ""
                    fetch_start = (last + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
                else:
                    old = None  # 需要更早的数据：整段重拉

        new = pd.DataFrame()
        if is_index:
            _, _, err = _sync_index(code, path, fetch_start, end)
            return code, 0, err

        errors = []
        for attempt in range(4):
            try:
                new = _fetch_daily_em(code, fetch_start, end)
                if not new.empty or attempt == 3:
                    break
            except Exception as e:  # noqa: BLE001  限流/断连 → 退避重试
                errors.append(f"{type(e).__name__}")
                time.sleep(1.5 * (attempt + 1))
        if new.empty and old is None:
            try:  # 东财彻底失败 → 腾讯兜底
                new = _fetch_daily_tx(code, fetch_start, end)
            except Exception as e:  # noqa: BLE001
                return code, 0, f"em:{','.join(errors)}; tx:{type(e).__name__}"

        if old is not None and not new.empty:
            merged = pd.concat([old, new]).drop_duplicates("date", keep="last").sort_values("date")
        elif old is not None:
            merged = old
        else:
            merged = new
        if merged is None or merged.empty:
            merged = pd.DataFrame(columns=["date"] + DAILY_FIELDS)
        merged.reset_index(drop=True).to_parquet(path)
        return code, len(new), ""
    except Exception as e:  # noqa: BLE001
        return code, 0, f"{type(e).__name__}: {str(e)[:120]}"


def _sync_index(code: str, path: Path, start: str, end: str) -> tuple[int, int, str]:
    """指数日线（baostock，一次性拉取，只保留 close）。"""
    try:
        bs = _BsSession.ensure()
        df = _bs_rows(bs.query_history_k_data_plus(INDEX_CODES[code], "date,close",
                                                   start_date=start, end_date=end, frequency="d"))
        if df.empty:
            return 0, 0, ""
        df["date"] = pd.to_datetime(df["date"])
        df["close"] = pd.to_numeric(df["close"], errors="coerce")
        if path.exists():
            old = pd.read_parquet(path)
            df = pd.concat([old, df]).drop_duplicates("date", keep="last")
        df.sort_values("date").reset_index(drop=True).to_parquet(path)
        return 0, len(df), ""
    except Exception as e:  # noqa: BLE001
        return 0, 0, f"{type(e).__name__}: {str(e)[:100]}"


def _sync_chunk(codes: list[str], start: str, end: str, is_index: bool) -> list[tuple[str, int, str]]:
    return [_sync_one(c, start, end, is_index) for c in codes]


@dataclass
class SyncReport:
    total: int = 0
    done: int = 0
    added_rows: int = 0
    errors: list[str] = None  # type: ignore[assignment]

    def __post_init__(self):
        self.errors = self.errors or []


def universe_codes(start: str, end: str, exclude_kcbj: bool = True) -> list[str]:
    """[start, end] 期间存续过的全部 A 股（含之后退市的，避免幸存者偏差）。"""
    basic = load_stock_basic()
    s, e = pd.Timestamp(start), pd.Timestamp(end)
    m = (basic["ipo_date"] <= e) & (basic["out_date"].isna() | (basic["out_date"] >= s))
    codes = basic.loc[m, "code"].tolist()
    if exclude_kcbj:
        codes = [c for c in codes if not is_kcbj(c)]
    return sorted(codes)


def sync_daily(start: str, end: str, codes: Iterable[str] | None = None,
               workers: int = 6, progress: Callable[[int, int], None] | None = None,
               should_stop: Callable[[], bool] | None = None,
               build: bool = True) -> SyncReport:
    """
    多进程同步全市场日线。baostock 是进程级连接，所以用进程池而不是线程池。
    首次全量（约 4800 只 × 3 年）大约 20–30 分钟，之后每天增量只要 1–2 分钟。
    """
    sync_stock_basic()
    codes = list(codes) if codes is not None else universe_codes(start, end)
    rep = SyncReport(total=len(codes))

    # 指数（3 个，主进程直接拉）
    for idx in INDEX_CODES:
        _, _, err = _sync_one(idx, start, end, is_index=True)
        if err:
            rep.errors.append(f"index {idx}: {err}")

    def _sequential(todo):
        for ch in todo:
            if should_stop and should_stop():
                break
            for code, n, err in _sync_chunk(ch, start, end, False):
                rep.done += 1
                rep.added_rows += n
                if err:
                    rep.errors.append(f"{code}: {err}")
            if progress:
                progress(rep.done, rep.total)

    chunk = max(5, min(40, len(codes) // max(workers, 1) // 4 or 10))
    if workers <= 1:
        _sequential([codes[i:i + chunk] for i in range(0, len(codes), chunk)])
    else:
        # 东财/腾讯接口无登录态，线程即可并行，且不会触发 baostock 的"同 IP 单连接"限制
        from concurrent.futures import ThreadPoolExecutor
        chunks = [codes[i:i + chunk] for i in range(0, len(codes), chunk)]
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for res in ex.map(lambda ch: _sync_chunk(ch, start, end, False), chunks):
                for code, n, err in res:
                    rep.done += 1
                    rep.added_rows += n
                    if err:
                        rep.errors.append(f"{code}: {err}")
                if progress:
                    progress(rep.done, rep.total)
                if should_stop and should_stop():
                    break
    stopped = bool(should_stop and should_stop())
    if build and not stopped:
        build_wide()
    return rep


# ---------------------------------------------------------------- 宽表

def build_wide() -> dict[str, int]:
    """把每只股票的小文件拼成 字段 → (日期 × 代码) 宽表，回测时一次读入。"""
    frames = []
    for f in sorted(_daily_dir().glob("*.parquet")):
        try:
            df = pd.read_parquet(f)
        except Exception:
            continue
        if df.empty:
            continue
        df = df.copy()
        df["code"] = f.stem
        frames.append(df)
    if not frames:
        return {}
    long = pd.concat(frames, ignore_index=True)
    # volume 单位不统一：不同数据源有的给「股」，有的给「手」（1 手 = 100 股）。
    # 用 amount/close 估出成交股数，与 volume 相比得出每只股票的换算系数：
    #   比值 ≈ 1   → volume 已经是股
    #   比值 ≈ 100 → volume 是手，需要 ×100
    # 不修正的话流通市值会小 100 倍，「按流通市值排序」就变成随机排序。
    with np.errstate(divide="ignore", invalid="ignore"):
        long["_px_ratio"] = (long["amount"] / long["close"]) / long["volume"]
    _med = long.groupby("code")["_px_ratio"].median()
    _lot = pd.Series(np.where(_med > 20, 100.0, 1.0), index=_med.index)
    long["_lot"] = long["code"].map(_lot).fillna(1.0).astype("float64")
    with np.errstate(divide="ignore", invalid="ignore"):
        long["float_mcap"] = np.where(long["turn"] > 0,
                                      long["close"] * long["volume"] * long["_lot"] / (long["turn"] / 100.0),
                                      np.nan)
    long = long.drop(columns=["_px_ratio", "_lot"])
    out = {}
    for field in WIDE_FIELDS:
        w = long.pivot_table(index="date", columns="code", values=field, aggfunc="last")
        w = w.sort_index().astype("float32")
        w.columns = w.columns.astype(str)
        w.to_parquet(_wide_dir() / f"{field}.parquet")
        out[field] = w.shape[1]
    # 流通市值：停牌日沿用最近一次可算出的值
    fm = pd.read_parquet(_wide_dir() / "float_mcap.parquet").ffill()
    fm.to_parquet(_wide_dir() / "float_mcap.parquet")
    (_wide_dir() / "_built_at.txt").write_text(datetime.now().isoformat(timespec="seconds"))
    return out


def load_wide(fields: Iterable[str] = WIDE_FIELDS) -> dict[str, pd.DataFrame]:
    d = _wide_dir()
    out = {}
    for f in fields:
        p = d / f"{f}.parquet"
        if not p.exists():
            raise FileNotFoundError(
                f"缺少面板数据 {p.name}，请先在「策略回测 → 因子选股」里点「同步数据」，"
                f"或运行 python scripts/sync_panel_data.py")
        out[f] = pd.read_parquet(p)
    return out


def load_index(code: str) -> pd.Series:
    p = _index_dir() / f"{code}.parquet"
    if not p.exists():
        return pd.Series(dtype="float64")
    df = pd.read_parquet(p)
    return df.set_index("date")["close"].astype("float64")


# ---------------------------------------------------------------- 财报（按报告期批量）

_EM_URL = "https://datacenter.eastmoney.com/securities/api/data/get"
FUND_TABLES = {
    "balance": ("RPT_F10_FINANCE_GBALANCE", "F10_FINANCE_GBALANCE",
                ["TOTAL_ASSETS", "TOTAL_LIABILITIES", "INVENTORY", "UNASSIGN_RPOFIT", "SHARE_CAPITAL"]),
    "income": ("RPT_F10_FINANCE_GINCOME", "APP_F10_GINCOME",
               ["TOTAL_OPERATE_INCOME", "TOTAL_OPERATE_COST", "OPERATE_COST", "SALE_EXPENSE",
                "MANAGE_EXPENSE", "TOTAL_PROFIT", "NETPROFIT", "NONBUSINESS_INCOME",
                "NONBUSINESS_EXPENSE", "BASIC_EPS"]),
    "cashflow": ("RPT_F10_FINANCE_GCASHFLOW", "APP_F10_GCASHFLOW", ["CCE_ADD"]),
}


def report_dates_between(start_year: int, end: date | None = None) -> list[str]:
    end = end or date.today()
    out = []
    for y in range(start_year, end.year + 1):
        for md in ("03-31", "06-30", "09-30", "12-31"):
            d = f"{y}-{md}"
            if pd.Timestamp(d) <= pd.Timestamp(end):
                out.append(d)
    return out


def _fetch_fund_report(table: str, report_date: str) -> pd.DataFrame:
    import requests
    tp, sty, cols = FUND_TABLES[table]
    rows, page = [], 1
    while True:
        r = requests.get(_EM_URL, params={
            "type": tp, "sty": sty, "filter": f"(REPORT_DATE='{report_date}')",
            "p": page, "ps": 500, "sr": -1, "st": "SECURITY_CODE",
            "source": "HSF10", "client": "PC",
        }, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
        j = r.json()
        res = j.get("result") or {}
        data = res.get("data") or []
        rows.extend(data)
        if page >= int(res.get("pages") or 0) or not data:
            break
        page += 1
    if not rows:
        return pd.DataFrame(columns=["code", "report_date", "notice_date"] + cols)
    df = pd.DataFrame(rows)
    df = df[df["SECURITY_CODE"].astype(str).str.fullmatch(r"\d{6}")]
    out = pd.DataFrame({
        "code": df["SECURITY_CODE"].astype(str),
        "report_date": pd.to_datetime(df["REPORT_DATE"]),
        "notice_date": pd.to_datetime(df["NOTICE_DATE"]),
    })
    for c in cols:
        out[c] = pd.to_numeric(df[c], errors="coerce") if c in df.columns else np.nan
    # 同一报告期有更正公告时，保留最早公告的那一版（回测当时只能看到它）
    out = out.sort_values("notice_date").drop_duplicates("code", keep="first")
    return out.reset_index(drop=True)


def sync_fundamentals(start_year: int, end: date | None = None,
                      progress: Callable[[int, int], None] | None = None,
                      should_stop: Callable[[], bool] | None = None) -> SyncReport:
    """拉 start_year 起的全部季度财报。已完结的报告期（距今超过 1 年）落盘后不再重拉。"""
    dates = report_dates_between(start_year, end)
    jobs = [(t, d) for d in dates for t in FUND_TABLES]
    rep = SyncReport(total=len(jobs))
    for t, d in jobs:
        if should_stop and should_stop():
            rep.errors.append("已手动停止")
            break
        path = _fund_dir() / f"{t}_{d.replace('-', '')}.parquet"
        stale = (not path.exists()) or (
            pd.Timestamp(d) > pd.Timestamp.today() - pd.Timedelta(days=400)
            and time.time() - path.stat().st_mtime > 12 * 3600)
        if stale:
            try:
                _fetch_fund_report(t, d).to_parquet(path)
            except Exception as e:  # noqa: BLE001
                rep.errors.append(f"{t} {d}: {type(e).__name__}: {str(e)[:100]}")
        rep.done += 1
        if progress:
            progress(rep.done, rep.total)
    return rep


def load_fundamentals() -> pd.DataFrame:
    """合并三张表 → 每行 (code, report_date)，notice_date 取三张表最晚的那个（都公布了才算可用）。"""
    parts: dict[str, list[pd.DataFrame]] = {t: [] for t in FUND_TABLES}
    for f in _fund_dir().glob("*.parquet"):
        t = f.stem.split("_")[0]
        if t in parts:
            parts[t].append(pd.read_parquet(f))
    merged = None
    for t, frames in parts.items():
        if not frames:
            continue
        df = pd.concat(frames, ignore_index=True).rename(columns={"notice_date": f"notice_{t}"})
        merged = df if merged is None else merged.merge(df, on=["code", "report_date"], how="outer")
    if merged is None:
        return pd.DataFrame()
    notice_cols = [c for c in merged.columns if c.startswith("notice_")]
    merged["notice_date"] = merged[notice_cols].max(axis=1)
    return merged.drop(columns=notice_cols).sort_values(["code", "report_date"]).reset_index(drop=True)


# ---------------------------------------------------------------- 状态

def status() -> dict:
    d = _daily_dir()
    files = list(d.glob("*.parquet"))
    built = _wide_dir() / "_built_at.txt"
    info = {
        "stocks_synced": len(files),
        "wide_built_at": built.read_text() if built.exists() else None,
        "fundamental_files": len(list(_fund_dir().glob("*.parquet"))),
        "date_range": None,
    }
    close = _wide_dir() / "close.parquet"
    if close.exists():
        try:
            idx = pd.read_parquet(close, columns=[]).index
            if len(idx):
                info["date_range"] = [idx.min().strftime("%Y-%m-%d"), idx.max().strftime("%Y-%m-%d")]
        except Exception:
            pass
    return info
