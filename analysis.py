"""Per-category metrics, vectorised over all funds at once."""
from __future__ import annotations

import re
import warnings
import numpy as np
import pandas as pd

from fundsdata import CATEGORIES

METRICS = {
    "cum_return": "Cumulative return",
    "ann_return": "Annualised return",
    "sharpe": "Sharpe ratio",
    "max_drawdown": "Max drawdown (smaller is better)",
    "volatility": "Volatility (lower is better)",
}
ASCENDING = {"volatility": True}

_TRACK_RULES = [(r"S&P|500", "S&P 500"), (r"הלכ|שריע", "הלכתי"), (r"שקל|כספי", "כספי שקלי"),
                (r"אג\"ח|אגח", "אג\"ח"), (r"מניות", "מניות"), (r"גיל|לבני|עד 50|50 עד|60", "לפי גיל"),
                (r"מדד|פאסיבי", "עוקב מדדים")]


def _track_from_name(name: str) -> str:
    for pat, label in _TRACK_RULES:
        if re.search(pat, str(name), re.I):
            return label
    return "כללי"


def category_data(all_: pd.DataFrame, cat: str, active_only: bool, public_only: bool, min_assets: float):
    """(meta per fund, wide monthly returns, latest month) for one category after the filters."""
    c = CATEGORIES[cat]
    d = all_[all_["dataset"] == c["dataset"]]
    if c["classifications"]:
        d = d[d["cls"].isin(c["classifications"])]
    if d.empty:
        return None
    latest = d["month"].max()
    last = d.sort_values("period").groupby("fund_id").tail(1).set_index("fund_id")
    keep = pd.Series(True, index=last.index)
    if active_only:
        keep &= last["month"] == latest
    if public_only and last["population"].notna().any():
        keep &= last["population"].fillna("").str.contains("כלל האוכלוסי")
    if min_assets:
        keep &= last["assets"].fillna(0) >= min_assets
    last = last[keep]
    d = d[d["fund_id"].isin(last.index)]
    track = (last["spec"].fillna("").astype(str) + " / " + last["sub_spec"].fillna("").astype(str)).str.strip(" /")
    if (track == "").any():
        inferred = last["cls"].fillna("").astype(str) + " - " + last["fund_name"].astype(str).map(_track_from_name)
        track = track.where(track != "", inferred)
    meta = pd.DataFrame({
        "fund_name": last["fund_name"].astype(str).str.strip(), "track": track.replace("", "ללא סיווג"),
        "manager": last["manager"], "mgmt_fee": last["mgmt_fee"], "deposit_fee": last["deposit_fee"],
        "assets_m": last["assets"], "ytd": last["ytd"], "y3_avg": last["y3"], "y5_avg": last["y5"],
    })
    wide = d.pivot_table(index="fund_id", columns="month", values="monthly", aggfunc="last").sort_index(axis=1)
    return meta, wide, latest


def compute_metrics(wide: pd.DataFrame, window: list[str], rf: float) -> pd.DataFrame:
    warnings.filterwarnings("ignore", category=RuntimeWarning)
    R = wide.reindex(columns=window).to_numpy(dtype=float) / 100.0
    have = ~np.isnan(R)
    n = have.sum(axis=1)
    wealth = np.cumprod(1 + np.where(have, R, 0.0), axis=1)
    cum = wealth[:, -1] - 1
    with np.errstate(invalid="ignore", divide="ignore"):
        ann = np.where(n > 0, (1 + cum) ** (12 / np.maximum(n, 1)) - 1, np.nan)
        vol = np.nanstd(np.where(have, R, np.nan), axis=1, ddof=1) * np.sqrt(12)
        sharpe = np.where(vol > 0, (ann - rf) / np.where(vol > 0, vol, 1), np.nan)
        peak = np.maximum.accumulate(np.concatenate([np.ones((len(R), 1)), wealth], axis=1), axis=1)[:, 1:]
        dd = wealth / peak - 1
        best = np.nanmax(np.where(have, R, np.nan), axis=1)
        worst = np.nanmin(np.where(have, R, np.nan), axis=1)
        pos = np.where(n > 0, (np.where(have, R, 0) > 0).sum(axis=1) / np.maximum(n, 1), np.nan)
    return pd.DataFrame({
        "months": n, "coverage": n / len(window), "cum_return": cum * 100, "ann_return": ann * 100,
        "volatility": vol * 100, "sharpe": sharpe, "max_drawdown": dd.min(axis=1) * 100,
        "best_month": best * 100, "worst_month": worst * 100, "positive_months": pos * 100,
    }, index=wide.index)


def window_months(start: str, end: str) -> list[str]:
    return [p.strftime("%Y-%m") for p in pd.period_range(start, end, freq="M")]


def analyse(data, start, end, rank_by, tracks, min_coverage, rf):
    """Ranked comparison table for one category and window, plus the window's monthly returns.
    `data` is the result of category_data()."""
    if data is None:
        return None
    meta, wide, latest = data
    if tracks:
        meta = meta[meta["track"].isin(tracks)]
        wide = wide.loc[wide.index.intersection(meta.index)]
    window = window_months(start, end)
    m = meta.join(compute_metrics(wide, window, rf))
    eligible = (m["coverage"] >= min_coverage) & (m["volatility"].fillna(0) > 0)
    asc = ASCENDING.get(rank_by, False)
    m["rank"] = m[rank_by].where(eligible).rank(ascending=asc, method="min").astype("Int64")
    m["rank_in_track"] = m[rank_by].where(eligible).groupby(m["track"]).rank(ascending=asc, method="min").astype("Int64")
    m = m.sort_values(["rank", rank_by], ascending=[True, asc], na_position="last")
    return {"table": m, "returns": wide.reindex(columns=window), "window": window, "latest": latest}
