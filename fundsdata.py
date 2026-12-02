"""Official Israeli savings-fund data (Capital Market Authority open data on data.gov.il).

Downloads Gemel-Net, Pension-Net and Insurance-Net through the CKAN datastore API,
politely (rate-limited, retried, circuit breaker), and keeps one shared cache on disk.
A GitHub Actions job runs `python refresh_data.py` daily and commits data/all_funds.parquet;
the Streamlit app only reads that file (and refreshes by itself only if the file is missing or stale).
"""
from __future__ import annotations

import json
import logging
import os
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import requests

log = logging.getLogger("fundsdata")

CKAN_API = os.getenv("CKAN_API", "https://data.gov.il/api/3/action")
HISTORY_START = os.getenv("HISTORY_START", "2010-01")
REFRESH_HOURS = float(os.getenv("REFRESH_HOURS", "24"))
MAX_WORKERS = int(os.getenv("MAX_WORKERS", "3"))
MAX_REQUESTS_PER_SEC = float(os.getenv("MAX_REQUESTS_PER_SEC", "2"))
PAGE_SIZE = 20000
MAX_RETRIES = 5
REQUEST_TIMEOUT = 120
MAX_CONSECUTIVE_FAILURES = 10


DATA_DIR = Path(os.getenv("DATA_DIR", Path(__file__).parent / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
CACHE_DIR = DATA_DIR / "tables"
CACHE_DIR.mkdir(exist_ok=True)
STORE_FILE = DATA_DIR / "all_funds.parquet"
META_FILE = DATA_DIR / "all_funds.json"

DATASETS = {
    "gemel": {"packages": ["gemelnet"], "url": "https://data.gov.il/dataset/gemelnet", "name": "Gemel-Net",
              "fallback": {"1999-2022": "91c849ed-ddc4-472b-bd09-0f5486cea35c",
                           "2023": "2016d770-f094-4a2e-983e-797c26479720",
                           "2024-now": "a30dcbea-a1d2-482c-ae29-8f781f5025fb"}},
    "pension": {"packages": ["pensia-net"], "url": "https://data.gov.il/dataset/pensia-net", "name": "Pension-Net",
                "fallback": {"1999-2022": "a66926f3-e396-4984-a4db-75486751c2f7",
                             "2023": "4694d5a7-5284-4f3d-a2cb-5887f43fb55e",
                             "2024-now": "6d47d6b5-cb08-488b-b333-f1e717b1e1bd"}},
    "insurance": {"packages": ["insurance"], "url": "https://data.gov.il/dataset/insurance", "name": "Insurance-Net",
                  "fallback": {"1999-2022": "584e6b69-174f-46c9-b8db-03925b4c68c6",
                               "2023": "672090ba-7893-4496-a07c-dc7e822cbf18",
                               "2024-now": "c6c62cc7-fe02-4b18-8f3e-813abfbb4647"}},
}

CATEGORIES = {
    "kupot_gemel":          {"label": "Provident funds · קופות גמל", "dataset": "gemel",
                             "classifications": ["תגמולים ואישית לפיצויים"]},
    "keren_hishtalmut":     {"label": "Study funds · קרנות השתלמות", "dataset": "gemel",
                             "classifications": ["קרנות השתלמות"]},
    "gemel_lehashkaa":      {"label": "Investment gemel · קופת גמל להשקעה", "dataset": "gemel",
                             "classifications": ["קופת גמל להשקעה"]},
    "pension":              {"label": "Pension funds · קרנות פנסיה", "dataset": "pension",
                             "classifications": None},
    "polisot_hisachon":     {"label": "Savings policies · פוליסות חיסכון", "dataset": "insurance",
                             "classifications": ["פוליסות שהונפקו החל משנת 2004"]},
    "hisachon_lekol_yeled": {"label": "Child savings · חיסכון לכל ילד", "dataset": "gemel",
                             "classifications": ["קופת גמל להשקעה - חסכון לילד"]},
}

FIELD_SYNONYMS = {
    "fund_id": ["FUND_ID"], "fund_name": ["FUND_NAME"], "cls": ["FUND_CLASSIFICATION"],
    "manager": ["MANAGING_CORPORATION", "PARENT_COMPANY_NAME", "CONTROLLING_CORPORATION"],
    "spec": ["SPECIALIZATION"], "sub_spec": ["SUB_SPECIALIZATION"], "population": ["TARGET_POPULATION"],
    "period": ["REPORT_PERIOD"], "monthly": ["MONTHLY_YIELD"], "ytd": ["YEAR_TO_DATE_YIELD"],
    "y3": ["AVG_ANNUAL_YIELD_TRAILING_3YRS"], "y5": ["AVG_ANNUAL_YIELD_TRAILING_5YRS"],
    "mgmt_fee": ["AVG_ANNUAL_MANAGEMENT_FEE"], "deposit_fee": ["AVG_DEPOSIT_FEE"], "assets": ["TOTAL_ASSETS"],
}


# ---------------------------------------------------------------- polite client
class _RateLimiter:
    def __init__(self, rps):
        self.base = self.interval = 1.0 / max(rps, 0.1)
        self._lock = threading.Lock()
        self._next = 0.0
        self._pause_until = 0.0

    def wait(self):
        with self._lock:
            now = time.monotonic()
            slot = max(now, self._next, self._pause_until)
            self._next = slot + self.interval
        if slot > now:
            time.sleep(slot - now + random.uniform(0, 0.1))

    def recover(self):
        with self._lock:
            self.interval = max(self.base, self.interval * 0.95)

    def back_off(self, seconds):
        with self._lock:
            self._pause_until = max(self._pause_until, time.monotonic() + seconds)
            self.interval = min(self.interval * 1.5, 10.0)
        log.warning("Server pushed back; pausing %.0fs", seconds)


class CircuitOpen(RuntimeError):
    pass


_limiter = _RateLimiter(MAX_REQUESTS_PER_SEC)
_tls = threading.local()
_fail_lock = threading.Lock()
_fails = 0


def _session():
    if not hasattr(_tls, "s"):
        _tls.s = requests.Session()
        _tls.s.headers.update({"User-Agent": "israeli-fund-compare (daily scheduled refresh; personal non-commercial use)"})
    return _tls.s


def ckan(action: str, **params):
    global _fails
    for attempt in range(1, MAX_RETRIES + 1):
        _limiter.wait()
        try:
            r = _session().get(f"{CKAN_API}/{action}", params=params, timeout=REQUEST_TIMEOUT)
        except requests.RequestException as exc:
            log.warning("[%d/%d] %s: %s", attempt, MAX_RETRIES, action, exc.__class__.__name__)
            time.sleep(min(2 ** attempt, 60) + random.random())
            continue
        if r.status_code in (429, 503):
            ra = r.headers.get("Retry-After", "")
            _limiter.back_off(float(ra) if ra.isdigit() else min(10 * 2 ** attempt, 300))
            continue
        if r.status_code >= 500:
            time.sleep(min(2 ** attempt, 60) + random.random())
            continue
        try:
            payload = r.json()
        except ValueError:
            payload = {}
        if r.ok and payload.get("success"):
            with _fail_lock:
                _fails = 0
            _limiter.recover()
            return payload["result"]
        raise RuntimeError(f"{action}: HTTP {r.status_code} {str(payload.get('error', ''))[:200]}")
    with _fail_lock:
        _fails += 1
        if _fails >= MAX_CONSECUTIVE_FAILURES:
            raise CircuitOpen("Too many consecutive failures")
    raise RuntimeError(f"{action}: giving up after {MAX_RETRIES} attempts")


def find_resources(key: str) -> dict[str, str]:
    cfg = DATASETS[key]
    for pkg in cfg["packages"]:
        try:
            res = ckan("package_show", id=pkg)["resources"]
        except CircuitOpen:
            raise
        except Exception as exc:
            log.info("package %s unavailable: %s", pkg, str(exc)[:80])
            continue
        tables = {r.get("name") or r["id"]: r["id"] for r in res
                  if r.get("datastore_active") and not re.search("שינויים|פירוט|change", r.get("name") or "", re.I)}
        if tables:
            return tables
    return cfg["fallback"]


# ---------------------------------------------------------------- download + cache
def _table_cache(rid):
    return CACHE_DIR / f"{rid}.parquet"


def _is_fresh(rid, force):
    meta = CACHE_DIR / f"{rid}.json"
    if force or not _table_cache(rid).exists() or not meta.exists():
        return False
    m = json.loads(meta.read_text())
    return m.get("final") or time.time() - m["saved"] < REFRESH_HOURS * 3600 * 0.9


def _download(tables: dict[str, dict[str, str]], force=False) -> dict[str, pd.DataFrame]:
    out, jobs = {}, []
    for key, res in tables.items():
        for label, rid in res.items():
            if _is_fresh(rid, force):
                out[rid] = pd.read_parquet(_table_cache(rid))
                continue
            info = ckan("datastore_search", resource_id=rid, limit=0)
            avail = {f["id"] for f in info["fields"]}
            if not {"REPORT_PERIOD", "MONTHLY_YIELD"} <= avail:
                continue
            fields = [n for syns in FIELD_SYNONYMS.values() for n in syns if n in avail]
            log.info("%s/%s: %s rows", key, label, info["total"])
            jobs += [(rid, fields, off) for off in range(0, info["total"], PAGE_SIZE)]

    def page(job):
        rid, fields, off = job
        res = ckan("datastore_search", resource_id=rid, limit=PAGE_SIZE, offset=off,
                   fields=",".join(fields), sort="_id")
        return rid, res["records"]

    if jobs:
        parts: dict[str, list] = {}
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
            for fut in as_completed([ex.submit(page, j) for j in jobs]):
                rid, recs = fut.result()
                parts.setdefault(rid, []).extend(recs)
        this_year = datetime.now().year * 100
        for rid, recs in parts.items():
            df = pd.DataFrame.from_records(recs)
            for c in df.columns:                      # keep parquet happy with mixed object columns
                if df[c].dtype == object:
                    df[c] = df[c].astype("string")
            df.to_parquet(_table_cache(rid), index=False)
            per = pd.to_numeric(df.get("REPORT_PERIOD"), errors="coerce")
            final = bool(per.notna().any() and per.max() < this_year)
            (CACHE_DIR / f"{rid}.json").write_text(json.dumps({"saved": time.time(), "final": final}))
            out[rid] = df
        log.info("Downloaded %d pages", len(jobs))
    return out


def _tidy(df: pd.DataFrame, dataset: str) -> pd.DataFrame:
    def col(key):
        for n in FIELD_SYNONYMS[key]:
            if n in df.columns:
                return df[n]
        return pd.Series(np.nan, index=df.index)

    t = pd.DataFrame({k: col(k) for k in FIELD_SYNONYMS})
    t["dataset"] = dataset
    t["period"] = pd.to_numeric(t["period"], errors="coerce")
    t["fund_id"] = pd.to_numeric(t["fund_id"], errors="coerce")
    t = t.dropna(subset=["fund_id", "period"])
    t["fund_id"] = t["fund_id"].astype(int)
    t["period"] = t["period"].astype(int)
    t["month"] = (t["period"] // 100).astype(str) + "-" + (t["period"] % 100).astype(str).str.zfill(2)
    for c in ("monthly", "ytd", "y3", "y5", "mgmt_fee", "deposit_fee", "assets"):
        t[c] = pd.to_numeric(t[c], errors="coerce")
    for c in ("fund_name", "cls", "manager", "spec", "sub_spec", "population"):
        t[c] = t[c].astype("string")
    return t[t["month"] >= HISTORY_START]


def refresh(force=False) -> pd.DataFrame:
    """Download what is stale, rebuild the combined table, save it. Returns the table."""
    t0 = time.time()
    tables = {k: find_resources(k) for k in DATASETS}
    frames = _download(tables, force=force)
    parts = [_tidy(frames[rid], k) for k, res in tables.items() for rid in res.values() if rid in frames]
    all_ = pd.concat(parts, ignore_index=True)
    all_ = all_.sort_values(["dataset", "fund_id", "period"]).drop_duplicates(["dataset", "fund_id", "period"], keep="last")
    all_ = all_.drop(columns=["period"])
    for c in ("cls", "dataset", "population", "spec", "sub_spec", "manager"):
        all_[c] = all_[c].astype("category")              # keeps the committed file small
    all_.to_parquet(STORE_FILE, index=False, compression="zstd")
    latest = {k: all_.loc[all_["dataset"] == k, "month"].max() for k in DATASETS if (all_["dataset"] == k).any()}
    META_FILE.write_text(json.dumps({"refreshed": datetime.now(timezone.utc).isoformat(timespec="minutes"),
                                     "rows": int(len(all_)), "latest": latest}, indent=1))
    log.info("Refresh done in %.0fs: %d rows, latest %s", time.time() - t0, len(all_), latest)
    return all_


# ---------------------------------------------------------------- reading
def load() -> tuple[pd.DataFrame | None, dict]:
    """The combined table and its metadata, as last saved (None if never refreshed)."""
    if not STORE_FILE.exists():
        return None, {}
    df = pd.read_parquet(STORE_FILE)
    for c in df.columns:
        if isinstance(df[c].dtype, pd.CategoricalDtype):
            df[c] = df[c].astype("string")
    df["period"] = (df["month"].str[:4] + df["month"].str[5:7]).astype(int)
    meta = json.loads(META_FILE.read_text()) if META_FILE.exists() else {}
    return df, meta


def age_hours(meta: dict) -> float:
    """Hours since the last successful refresh (file times are unreliable after a git clone)."""
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(meta["refreshed"])).total_seconds() / 3600
    except (KeyError, ValueError, TypeError):
        return float("inf")
