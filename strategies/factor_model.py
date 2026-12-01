"""
因子模型：标准化 · 中性化 · IC 诊断 · 滚动重训
=============================================

解决的问题（对应原版 17 因子模型的三个硬伤）：
1. 量级失衡 —— 原版系数从 -1362 到 -5.4e-12，跨度 14 个数量级，大数值因子实际
   垄断了整组分数。这里先把每个因子转成截面百分位，量级统一到 [0, 1]。
2. 风格混杂 —— 原版没有中性化，因子里的市值暴露会伪装成 alpha。这里对
   log(流通市值)（以及可选的行业哑变量）做截面回归取残差。
3. 系数过时 —— 原版是写死的常数。这里用 Fama-MacBeth 截面回归 + 滚动窗口，
   每个调仓日只用「之前 N 个月」的系数，杜绝未来函数。

主要接口：
    normalize_cross_section(fdf, fmc, industry)   截面标准化 + 中性化
    forward_returns(close, tradestatus, dates, h) 未来 h 日收益
    ic_table(...)                                 RankIC 诊断
    fama_macbeth(...)                             每期截面回归系数
    rolling_weights(fm_coefs, window)             滚动平均权重（已 shift，无未来函数）
    score_from_weights(fdf_norm, weights)         组合分
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from strategies import factors as F


# ================================================================ 标准化 / 中性化

def _rank_pct(s: pd.Series) -> pd.Series:
    """截面百分位，映射到 [0, 1]；缺失保持缺失。抗极端值，优于 z-score。"""
    if s.notna().sum() < 30:
        return pd.Series(np.nan, index=s.index)
    r = s.rank(pct=True)
    return r


def _neutralize(y: np.ndarray, X: np.ndarray, min_n: int = 50) -> np.ndarray:
    """y 对 X（含常数项）做 OLS，返回残差；样本不足时原样返回。"""
    out = np.full_like(y, np.nan, dtype="float64")
    mask = np.isfinite(y) & np.all(np.isfinite(X), axis=1)
    if mask.sum() < min_n:
        return out
    beta, *_ = np.linalg.lstsq(X[mask], y[mask], rcond=None)
    out[mask] = y[mask] - X[mask] @ beta
    return out


def normalize_cross_section(fdf: pd.DataFrame,
                            fmc: pd.Series | None = None,
                            industry: pd.Series | None = None,
                            min_n: int = 50) -> pd.DataFrame:
    """
    对一张截面因子表（行=股票, 列=因子）做：
        百分位化 → 对 log 流通市值(+行业哑变量) 回归取残差 → 截面 z-score

    返回结构同 fdf。缺失过多的列整列置 NaN。
    """
    idx = fdf.index
    # 解释变量：常数 + log 市值（+ 行业哑变量）
    parts = [np.ones((len(idx), 1))]
    if fmc is not None:
        lm = np.log(fmc.reindex(idx).astype("float64").replace(0, np.nan))
        if lm.notna().sum() >= min_n:          # 市值缺失严重时退化为不中性化
            lm = lm.fillna(lm.median()).to_numpy().reshape(-1, 1)
            parts.append(lm)
    if industry is not None:
        ind = industry.reindex(idx).fillna("__unknown__").astype(str)
        dummies = pd.get_dummies(ind).to_numpy(dtype="float64")
        if dummies.shape[1] > 1:
            parts.append(dummies[:, 1:])
    X = np.hstack(parts)

    out = pd.DataFrame(index=idx)
    for col in fdf.columns:
        p = _rank_pct(fdf[col])
        y = p.to_numpy(dtype="float64")
        resid = _neutralize(y, X, min_n=min_n)
        # 残差再标准化，方便跨因子加权
        mu, sd = np.nanmean(resid), np.nanstd(resid)
        if np.isfinite(sd) and sd > 1e-12:
            out[col] = (resid - mu) / sd
        else:
            out[col] = resid
    return out


# ================================================================ 收益 / IC

def forward_returns(close: pd.DataFrame, tradestatus: pd.DataFrame,
                    dates: pd.DatetimeIndex, horizon: int = 5) -> pd.DataFrame:
    """
    每个采样日的 h 日远期收益（行=采样日, 列=股票）。
    只保留采样日可交易（tradestatus>0）且收盘价有效的股票。
    """
    rows, out_idx = [], []
    for i, d in enumerate(dates):
        if i + horizon >= len(dates):
            break
        d2 = dates[i + horizon]
        r = close.loc[d2] / close.loc[d] - 1.0
        tradable = tradestatus.loc[d].fillna(0) > 0
        rows.append(r.where(tradable))
        out_idx.append(d)
    return pd.DataFrame(rows, index=pd.DatetimeIndex(out_idx))


def _spearman(a: pd.Series, b: pd.Series) -> float:
    m = a.notna() & b.notna()
    if m.sum() < 100:
        return np.nan
    return float(a[m].rank().corr(b[m].rank()))


def ic_table(fdf_by_date: dict[pd.Timestamp, pd.DataFrame],
             fwd: pd.DataFrame,
             factors: list[str] | None = None) -> pd.DataFrame:
    """
    逐期 RankIC：因子值 vs 未来收益的秩相关。
    返回长表：date / factor / ic / n
    """
    factors = factors or [c for c in F.ALL_FACTORS]
    rows = []
    for d, fdf in fdf_by_date.items():
        if d not in fwd.index:
            continue
        y = fwd.loc[d]
        for f in factors:
            if f not in fdf.columns:
                continue
            x = fdf[f]
            m = x.notna() & y.reindex(x.index).notna()
            ic = _spearman(x, y)
            if np.isfinite(ic):
                rows.append({"date": d, "factor": f, "ic": ic, "n": int(m.sum())})
    return pd.DataFrame(rows)


def summarize_ic(ic_df: pd.DataFrame) -> pd.DataFrame:
    """按年汇总：IC 均值 / 标准差 / ICIR / 胜率。"""
    if ic_df.empty:
        return pd.DataFrame()
    df = ic_df.copy()
    df["year"] = df["date"].dt.year
    g = df.groupby(["year", "factor"])["ic"]
    out = pd.DataFrame({
        "mean": g.mean(),
        "std": g.std(),
        "count": g.count(),
        "winrate": g.apply(lambda s: float((s > 0).mean())),
    })
    out["icir"] = out["mean"] / out["std"].replace(0, np.nan)
    return out.reset_index()


# ================================================================ Fama-MacBeth + 滚动权重

def fama_macbeth(fdf_by_date: dict[pd.Timestamp, pd.DataFrame],
                 fwd: pd.DataFrame,
                 factors: list[str] | None = None,
                 min_n: int = 200) -> pd.DataFrame:
    """
    每期做一次截面回归：fwd_ret ~ Σ β × 标准化因子，返回每期系数（行=日期）。
    因子应先经过 normalize_cross_section。
    """
    factors = factors or list(F.ALL_FACTORS)
    rows = []
    for d, fdf in fdf_by_date.items():
        if d not in fwd.index:
            continue
        cols = [f for f in factors if f in fdf.columns]
        if not cols:
            continue
        X = fdf[cols].to_numpy(dtype="float64")
        y = fwd.loc[d].reindex(fdf.index).to_numpy(dtype="float64")
        mask = np.all(np.isfinite(X), axis=1) & np.isfinite(y)
        if mask.sum() < min_n:
            continue
        Xm = np.column_stack([np.ones(mask.sum()), X[mask]])
        beta, *_ = np.linalg.lstsq(Xm, y[mask], rcond=None)
        rows.append({"date": d, **dict(zip(cols, beta[1:]))})
    return pd.DataFrame(rows).set_index("date") if rows else pd.DataFrame()


def rolling_weights(fm: pd.DataFrame, window: int = 12) -> pd.DataFrame:
    """
    滚动平均系数。关键：用「截至上一期」的数据，当期不参与，避免未来函数。
    window 单位 = 期数（一周一期时 12 ≈ 3 个月）。
    """
    if fm.empty:
        return fm
    mp = min(window, max(3, window // 2)) if window >= 3 else max(1, window - 1)
    return fm.rolling(window, min_periods=max(1, mp)).mean().shift(1)


def score_from_weights(fdf_norm: pd.DataFrame, weights: pd.Series) -> pd.Series:
    """组合分 = Σ 权重 × 标准化因子。缺失因子按 0 处理（即中性）。返回 Series（index 同 fdf_norm）。"""
    w = weights.reindex(fdf_norm.columns).fillna(0.0)
    if w.abs().sum() == 0:
        return pd.Series(0.0, index=fdf_norm.index)
    vals = fdf_norm.fillna(0.0).to_numpy() @ w.to_numpy()
    return pd.Series(vals, index=fdf_norm.index)


# ================================================================ 权重落盘

WEIGHTS_PATH = Path(__file__).resolve().parents[1] / "configs" / "factor_weights.json"


def save_weights(weights: pd.Series, path: Path | None = None,
                 meta: dict | None = None) -> Path:
    path = Path(path or WEIGHTS_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "weights": {k: float(v) for k, v in weights.items() if np.isfinite(v)},
        "meta": meta or {},
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_weights(path: Path | None = None) -> tuple[pd.Series, dict]:
    path = Path(path or WEIGHTS_PATH)
    if not path.exists():
        return pd.Series(dtype="float64"), {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return pd.Series(payload.get("weights", {}), dtype="float64"), payload.get("meta", {})
