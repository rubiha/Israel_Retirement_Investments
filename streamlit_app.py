"""Israeli savings funds compared: Gemel, Hishtalmut, Pension and more, from the official open data."""
from __future__ import annotations

import logging
import os
import threading
import time

import pandas as pd
import streamlit as st

import fundsdata
from analysis import METRICS, analyse, category_data
from charts import heatmap_fig, timeline_fig
from fundsdata import CATEGORIES, DATASETS
from report import export_files

st.set_page_config(page_title="Israeli fund comparison · השוואת קופות גמל, השתלמות ופנסיה",
                   page_icon="📈", layout="wide")

STALE_AFTER_HOURS = 20        # older data is refreshed by the app itself, in the background
WINDOWS = {"1 year": 12, "3 years": 36, "5 years": 60, "10 years": 120, "Custom": None}


def setting(name: str, default: str = "") -> str:
    """Read a value from Streamlit secrets, then environment variables."""
    try:
        if name in st.secrets:
            return str(st.secrets[name]).strip()
    except Exception:          # no secrets file at all
        pass
    return os.getenv(name, default).strip()


TABLE_ROWS = int(setting("TABLE_ROWS", "25"))
# Visitor counter: a free hits.sh badge (counts page loads; "today / total"); shown once, in the sidebar. Set COUNTER_KEY in Secrets to your
# app's address (e.g. "israeli-funds.streamlit.app") so the count is yours alone. COUNTER_KEY = "off" hides it.
COUNTER_KEY = setting("COUNTER_KEY", "israeli-fund-compare.streamlit.app").removeprefix("https://").strip("/")
COUNTER_BADGE = ("" if COUNTER_KEY.lower() == "off" else
                 f"![visitors](https://hits.sh/{COUNTER_KEY}.svg?view=today-total&label=visitors%20today%20%2F%20total"
                 f"&color=257de0&labelColor=555555)")
DONATE = [(label, setting(key)) for label, key in
          [("☕ Buy Me a Coffee", "BMC_URL"), ("💙 PayPal", "PAYPAL_URL"), ("🎗 Patreon", "PATREON_URL")]]


# ---------------------------------------------------------------- data (shared by all visitors)
@st.cache_resource(ttl=3600, show_spinner="Loading the official data…")
def get_data():
    df, meta = fundsdata.load()
    if df is None:                       # very first start with no data file: must wait for it
        try:
            fundsdata.refresh()
            df, meta = fundsdata.load()
        except Exception as exc:
            meta = {**meta, "error": str(exc)[:200]}
    return df, meta


@st.cache_resource
def _refresh_state():
    """One shared record per app process, so only one background refresh runs at a time."""
    return {"lock": threading.Lock(), "running": False, "last_try": 0.0}


def refresh_in_background_if_stale(meta: dict):
    """Keep serving the current data; if it is old, fetch new data in a background thread.
    (The daily GitHub Action normally keeps data/ fresh; this makes the app independent of it.)"""
    if fundsdata.age_hours(meta) < STALE_AFTER_HOURS:
        return
    state = _refresh_state()
    with state["lock"]:
        if state["running"] or time.time() - state["last_try"] < 3600:
            return
        state["running"], state["last_try"] = True, time.time()

    def work():
        try:
            fundsdata.refresh()
            get_data.clear()             # next page view picks up the new file
            get_category.clear()
        except Exception:
            logging.exception("Background refresh failed")
        finally:
            state["running"] = False

    threading.Thread(target=work, daemon=True, name="data-refresh").start()


@st.cache_data(ttl=6 * 3600, max_entries=64, show_spinner=False)
def get_category(cat, active_only, public_only, min_assets, data_key):
    df, _ = get_data()
    return category_data(df, cat, active_only, public_only, min_assets)


@st.cache_data(ttl=6 * 3600, max_entries=32, show_spinner="Preparing the PDF…")
def make_pdf(_table, title, subtitle, top_n, key):
    return export_files(_table, title, subtitle, top_n)


df, meta = get_data()
refresh_in_background_if_stale(meta)

# ---------------------------------------------------------------- header
st.title("Israeli savings funds compared")
st.markdown("##### השוואת קופות גמל, קרנות השתלמות, פנסיה ועוד, לפי הנתונים הרשמיים של רשות שוק ההון")
donate_links = " · ".join(f"[{label}]({url})" for label, url in DONATE if url)
if df is None:
    st.error("The official data could not be loaded right now. Please try again later."
             + (f"\n\n`{meta.get('error')}`" if meta.get("error") else ""))
    st.stop()
latest = meta.get("latest", {})
st.caption(f"Data up to **{max(latest.values()) if latest else '?'}** · refreshed {meta.get('refreshed', '?')[:16]} UTC · "
           + " · ".join(f"[{d['name']}]({d['url']})" for d in DATASETS.values()))
if donate_links:
    st.markdown(f"**Find this useful? Help keep it free:** {donate_links}")

months = sorted(df["month"].unique())

# ---------------------------------------------------------------- controls
with st.sidebar:
    st.header("Compare · השוואה")
    cat = st.selectbox("Category · קטגוריה", list(CATEGORIES), index=1, format_func=lambda k: CATEGORIES[k]["label"])
    rank_by = st.selectbox("Rank by · דירוג לפי", list(METRICS), format_func=METRICS.get)
    top_n = st.slider("Top N highlighted", 3, 15, 5)
    preset = st.radio("Time window · תקופה", list(WINDOWS), index=1, horizontal=True)
    if preset == "Custom":
        start, end = st.select_slider("From / to", options=months, value=(months[max(0, len(months) - 36)], months[-1]))
    else:
        end = months[-1]
        start = max(months[0], (pd.Period(end, "M") - WINDOWS[preset] + 1).strftime("%Y-%m"))
    with st.expander("Filters · סינון"):
        active_only = st.checkbox("Active funds only", True)
        public_only = st.checkbox("Open to the general public only", True)
        min_assets = st.number_input("Minimum fund size (M NIS)", 0, 100000, 0, step=100)
        min_cov = st.slider("Min. months with data in the window (%)", 50, 100, 90, step=5)
        rf = st.number_input("Risk-free rate for Sharpe (%/year)", 0.0, 15.0, 4.0, step=0.25)

data = get_category(cat, active_only, public_only, float(min_assets), meta.get("refreshed"))
if data is None:
    st.warning("No funds match these filters.")
    st.stop()
all_tracks = sorted(data[0]["track"].dropna().unique().tolist())
with st.sidebar:
    tracks = st.multiselect("Tracks (empty = all) · מסלולים", all_tracks)
    if donate_links or COUNTER_BADGE:
        st.divider()
    if donate_links:
        st.markdown("**Support this free tool · תמיכה**")
        for label, url in DONATE:
            if url:
                st.link_button(label, url, width="stretch")
    if COUNTER_BADGE:
        st.markdown(COUNTER_BADGE)

res = analyse(data, start, end, rank_by, tracks, min_cov / 100, rf / 100)
t = res["table"]
ranked = t.dropna(subset=["rank"])
top = ranked.head(top_n)

# ---------------------------------------------------------------- results
st.subheader(CATEGORIES[cat]["label"])
st.markdown(f"**{len(t)} options**, {len(ranked)} ranked by **{METRICS[rank_by]}** over "
            f"**{res['window'][0]} → {res['window'][-1]}** ({len(res['window'])} months).")
if top.empty:
    st.info("No fund has enough data in this window. Try a shorter window or lower the coverage requirement.")
else:
    cols = st.columns(min(len(top), 5))
    for i, (fid, r) in enumerate(top.head(5).iterrows()):
        cols[i].metric(f"#{i + 1}", f"{r['cum_return']:.1f}%",
                       f"{r['ann_return']:.1f}% / year", delta_color="off", help=r["fund_name"])
        cols[i].caption(r["fund_name"])
    st.plotly_chart(timeline_fig(res, top), width="stretch")
    st.plotly_chart(heatmap_fig(res, top), width="stretch")

st.markdown(f"#### Comparison table (first {TABLE_ROWS} of {len(t)}; download the full table below)")
view = t.reset_index()[["rank", "fund_name", "track", "manager", "cum_return", "ann_return", "volatility", "sharpe",
                        "max_drawdown", "mgmt_fee", "deposit_fee", "assets_m", "months", "fund_id"]]
pct = lambda label: st.column_config.NumberColumn(label, format="%.2f%%")
st.dataframe(view.head(TABLE_ROWS), hide_index=True, width="stretch", column_config={
    "rank": st.column_config.NumberColumn("Rank", format="%d"), "fund_name": "Fund", "track": "Track",
    "manager": "Manager", "cum_return": pct("Cum. return"), "ann_return": pct("Annualised"),
    "volatility": pct("Volatility"), "sharpe": st.column_config.NumberColumn("Sharpe", format="%.2f"),
    "max_drawdown": pct("Max drawdown"), "mgmt_fee": pct("Mgmt fee"), "deposit_fee": pct("Deposit fee"),
    "assets_m": st.column_config.NumberColumn("Assets (M NIS)", format="%,.0f"),
    "months": "Months", "fund_id": st.column_config.NumberColumn("Fund ID", format="%d")})

subtitle = f"{len(t)} options, {res['window'][0]} to {res['window'][-1]}, ranked by {rank_by}"
c1, c2 = st.columns(2)
c1.download_button("⬇ Full table (CSV)", t.reset_index().drop(columns=["coverage"]).to_csv(index=False).encode("utf-8-sig"),
                   file_name=f"{cat}_{res['window'][0]}_{res['window'][-1]}.csv", mime="text/csv")
if c2.button("Prepare full table as PDF"):
    key = (cat, start, end, rank_by, tuple(tracks), active_only, public_only, min_assets, min_cov, rf, top_n,
           meta.get("refreshed"))
    _, pdf_path = make_pdf(t, CATEGORIES[cat]["label"], subtitle, top_n, key)
    with open(pdf_path, "rb") as fh:
        c2.download_button("⬇ Download PDF", fh.read(), file_name=f"{cat}_{res['window'][0]}_{res['window'][-1]}.pdf",
                           mime="application/pdf")

# ---------------------------------------------------------------- footer
st.divider()
st.markdown(
    "**Source:** Capital Market, Insurance and Savings Authority, Ministry of Finance, open data on "
    "[data.gov.il](https://data.gov.il) (Gemel-Net, Pension-Net, Insurance-Net). Returns are net of management "
    "fees as reported by the funds. Pension tracks are inferred from fund names.\n\n"
    "**This is not investment advice.** Past returns do not predict future returns. Check fees, risk level and your "
    "personal situation, and consult a licensed advisor before making changes.")
if donate_links:
    st.markdown(f"**Support this project:** {donate_links}")
