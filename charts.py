"""Plotly figures and the on-page table."""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go

SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
DIVERGING = [[0, "#f47230"], [0.5, "#f2f2f2"], [1, "#257de0"]]


def _short(name, n=48):
    name = str(name)
    return name if len(name) <= n else name[: n - 1] + "…"


def timeline_fig(res, top):
    R = res["returns"].loc[res["table"].dropna(subset=["rank"]).index] / 100
    cum = (1 + R.fillna(0)).cumprod(axis=1) * 100 - 100
    x = ["start"] + res["window"]
    cum.insert(0, "start", 0.0)
    fig = go.Figure()
    # every other ranked fund as one grey trace (fast even with hundreds of funds)
    others = cum.drop(index=top.index, errors="ignore")
    gx, gy = [], []
    for _, row in others.iterrows():
        gx += x + [None]
        gy += list(row.values) + [None]
    fig.add_trace(go.Scatter(x=gx, y=gy, mode="lines", line=dict(color="#d0d0d0", width=1),
                             name=f"Other funds ({len(others)})", hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=x, y=cum.median().values, mode="lines", line=dict(color="#666", width=2, dash="dash"),
                             name="Median", hovertemplate="Median: %{y:.1f}%<extra></extra>"))
    for i, fid in enumerate(top.index):
        color = SERIES[i] if i < len(SERIES) else "#444"
        nm = top.loc[fid, "fund_name"]
        fig.add_trace(go.Scatter(
            x=x, y=cum.loc[fid].values, mode="lines", line=dict(color=color, width=2.5),
            name=f"#{i + 1} {_short(nm, 40)}",
            hovertemplate=f"#{i + 1} {nm}<br>%{{x}}: %{{y:.1f}}%<extra></extra>"))
    fig.update_layout(
        title=f"Cumulative return, {res['window'][0]} to {res['window'][-1]}",
        yaxis=dict(ticksuffix="%", gridcolor="#e6e6e6", zeroline=True, zerolinecolor="#999"),
        xaxis=dict(showgrid=False), plot_bgcolor="white", hovermode="closest", height=520,
        legend=dict(orientation="h", y=-0.15), margin=dict(l=50, r=20, t=60, b=40))
    return fig


def heatmap_fig(res, top):
    H = res["returns"].loc[top.index]
    lim = float(np.nanmax(np.abs(H.to_numpy()))) if H.notna().any().any() else 1
    labels = [f"#{i + 1} {_short(n, 30)}" for i, n in enumerate(top["fund_name"])]
    fig = go.Figure(go.Heatmap(
        z=H.values, x=list(H.columns), y=labels, zmid=0, zmin=-lim, zmax=lim, colorscale=DIVERGING,
        text=np.where(np.isnan(H.values), "", np.round(H.values, 1).astype(str)),
        texttemplate="%{text}" if H.shape[1] <= 36 else None,
        hovertemplate="%{y}<br>%{x}: %{z:.2f}%<extra></extra>", colorbar=dict(ticksuffix="%")))
    fig.update_layout(title="Monthly returns of the top funds (blue = gain, orange = loss)",
                      yaxis=dict(autorange="reversed"), height=140 + 38 * len(top),
                      margin=dict(l=20, r=20, t=50, b=40), plot_bgcolor="white")
    return fig
