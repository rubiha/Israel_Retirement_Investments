"""Full comparison table as a printable PDF (one row per fund, landscape A3) and CSV."""
from __future__ import annotations

import re
import tempfile
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402

INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"


def _native_rtl() -> bool:
    try:
        from matplotlib._text_helpers import layout
        from matplotlib.font_manager import FontProperties, findfont, get_font
        font = get_font(findfont(FontProperties(family="DejaVu Sans")))
        return next(iter(layout("אב", font))).char == "ב"
    except Exception:
        return False


NATIVE_RTL = _native_rtl()


def fix_heb(text: str) -> str:
    text = str(text)
    if NATIVE_RTL or not re.search(r"[֐-׿]", text):
        return text
    toks = re.split(r"(\s+)", text)
    return "".join(t[::-1] if re.search(r"[֐-׿]", t) else t for t in reversed(toks))


PDF_COLS = [("rank", "Rank", "int"), ("rank_in_track", "Rank in\ntrack", "int"), ("fund_id", "Fund\nID", "int"),
            ("fund_name", "Fund", "text"), ("track", "Track", "text"),
            ("cum_return", "Cum.\nreturn", "pct"), ("ann_return", "Annual.\nreturn", "pct"),
            ("volatility", "Volat.", "pct"), ("sharpe", "Sharpe", "num"), ("max_drawdown", "Max\ndrawdown", "pct"),
            ("best_month", "Best\nmonth", "pct"), ("worst_month", "Worst\nmonth", "pct"),
            ("positive_months", "Positive\nmonths", "pct0"), ("months", "Months", "int"),
            ("mgmt_fee", "Mgmt\nfee", "pct"), ("deposit_fee", "Deposit\nfee", "pct"),
            ("assets_m", "Assets\n(M NIS)", "money"), ("ytd", "YTD", "pct"),
            ("y3_avg", "3Y avg\nannual", "pct"), ("y5_avg", "5Y avg\nannual", "pct")]


def _fmt(v, kind):
    if v is None or v is pd.NA or (isinstance(v, float) and np.isnan(v)):
        return "–"
    return {"int": lambda x: f"{int(x)}", "pct": lambda x: f"{x:.2f}%", "pct0": lambda x: f"{x:.0f}%",
            "num": lambda x: f"{x:.2f}", "money": lambda x: f"{x:,.0f}",
            "text": lambda x: fix_heb(str(x).strip())}[kind](v)


def export_files(table: pd.DataFrame, title: str, subtitle: str, top_n: int) -> tuple[str, str]:
    """Write CSV and PDF to a temp folder; return their paths."""
    out = Path(tempfile.mkdtemp(prefix="funds_"))
    stamp = datetime.now().strftime("%Y%m%d")
    t = table.reset_index()
    csv_path = out / f"fund_comparison_{stamp}.csv"
    t.drop(columns=["coverage"], errors="ignore").to_csv(csv_path, index=False, encoding="utf-8-sig")
    pdf_path = out / f"fund_comparison_{stamp}.pdf"

    cols = [(c, h, k) for c, h, k in PDF_COLS if c in t.columns and not t[c].isna().all()]
    cells = [[_fmt(v, k) for (_, _, k), v in zip(cols, row)] for row in t[[c for c, _, _ in cols]].itertuples(index=False)]
    widths = [max([len(r[j]) for r in cells] + [max(len(x) for x in h.split("\n"))]) + 2 for j, (_, h, _) in enumerate(cols)]
    page_w, page_h, margin, per_page = 16.54, 11.69, 0.4, 40
    font = min(8.0, (page_w - 2 * margin) * 72 / (sum(widths) * 0.56))
    xs = np.concatenate([[0], np.cumsum(widths)]) / sum(widths)
    pages = max(1, int(np.ceil(len(cells) / per_page)))
    with PdfPages(pdf_path) as pdf:
        for pg in range(pages):
            chunk = cells[pg * per_page:(pg + 1) * per_page]
            fig = plt.figure(figsize=(page_w, page_h))
            ax = fig.add_axes([margin / page_w, margin / page_h, 1 - 2 * margin / page_w, 1 - 2.2 * margin / page_h])
            ax.axis("off")
            rh = 1 / (per_page + 1.6)
            fig.text(margin / page_w, 1 - 0.55 * margin / page_h, f"{fix_heb(title)}  -  {subtitle}   [page {pg + 1}/{pages}]",
                     fontsize=12, fontweight="bold", color=INK, va="top")
            ax.add_patch(plt.Rectangle((0, 1 - 1.6 * rh), 1, 1.6 * rh, color="#2E4057", lw=0))
            for j, (_, h, k) in enumerate(cols):
                ax.text(xs[j + 1] - 0.003, 1 - 0.8 * rh, h, ha="right", va="center", fontsize=font, color="white", fontweight="bold")
            for i, row in enumerate(chunk):
                y = 1 - (1.6 + i + 0.5) * rh
                top = row[0].isdigit() and int(row[0]) <= top_n
                if top or i % 2:
                    ax.add_patch(plt.Rectangle((0, y - rh / 2), 1, rh, color="#dbe9fa" if top else "#f4f5f7", lw=0))
                for j, v in enumerate(row):
                    ax.text(xs[j + 1] - 0.003, y, v, ha="right", va="center", fontsize=font, color=INK,
                            fontweight="bold" if top else "normal")
            for xv in xs[1:-1]:
                ax.axvline(xv, color=GRID, lw=0.5)
            ax.set_xlim(0, 1)
            ax.set_ylim(0, 1)
            fig.text(margin / page_w, 0.35 * margin / page_h,
                     f"Highlighted: top {top_n}. Returns are net of management fees as reported to the Capital Market, "
                     f"Insurance and Savings Authority (data.gov.il). Not investment advice. Generated {datetime.now():%Y-%m-%d}.",
                     fontsize=7.5, color=INK2)
            pdf.savefig(fig)
            plt.close(fig)
    return str(csv_path), str(pdf_path)
