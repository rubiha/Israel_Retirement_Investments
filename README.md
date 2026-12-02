# Israeli fund compare · השוואת קופות גמל, השתלמות ופנסיה

Compare every Israeli Gemel, Hishtalmut, Pension and savings fund using official Ministry of Finance data, with top performers, fees and timelines for any period.

**Categories:** provident funds (קופות גמל), study funds (קרנות השתלמות), investment gemel (קופת גמל להשקעה),
pension funds (קרנות פנסיה), savings policies (פוליסות חיסכון) and child savings (חיסכון לכל ילד).

**Features**
* Any time window from 2010 to the latest published month (1/3/5/10-year presets or custom)
* Rank by cumulative or annualised return, Sharpe ratio, max drawdown or volatility
* Top N highlighted on an interactive cumulative-return timeline and a monthly-returns heatmap
* Comparison table with official management and deposit fees and fund size; full table as CSV or PDF
* Filters: track, active funds, open-to-public funds, minimum fund size, data coverage

**Data:** the Capital Market, Insurance and Savings Authority's open data on data.gov.il:
[Gemel-Net](https://data.gov.il/dataset/gemelnet), [Pension-Net](https://data.gov.il/dataset/pensia-net),
[Insurance-Net](https://data.gov.il/dataset/insurance). A GitHub Action refreshes `data/all_funds.parquet`
once a day; the app only reads that file, so visitors never call the government API.

## Files
| File | Purpose |
|---|---|
| `streamlit_app.py` | the app |
| `fundsdata.py` | polite data.gov.il client (rate limit, retries, cache) and data preparation |
| `analysis.py` | metrics for every fund in a window (vectorised) |
| `charts.py` / `report.py` | Plotly charts / PDF + CSV export |
| `refresh_data.py` | downloads the data and writes `data/all_funds.parquet` |
| `.github/workflows/refresh-data.yml` | runs `refresh_data.py` daily and commits the result |

## Run locally
```bash
pip install -r requirements.txt
python refresh_data.py      # first time: about 1-3 minutes
streamlit run streamlit_app.py
```

## Support links and visitor counter
Set `BMC_URL`, `PAYPAL_URL` and/or `PATREON_URL` in the app's **Secrets** (see `.streamlit/secrets.toml.example`);
they appear as buttons in the sidebar, under the page header and in the footer.
The visitor counter is a free [hits.sh](https://hits.sh) badge (page loads, today / total) in the sidebar and footer.
Set `COUNTER_KEY` to your app's address so the count is yours; `COUNTER_KEY = "off"` hides it.

## Disclaimer
Not investment advice. Past returns do not predict future returns. Returns are net of management fees as
reported to the regulator. Pension tracks are inferred from fund names because Pension-Net has no track columns.

## License
MIT (code). The data is published by the Israeli Ministry of Finance on data.gov.il under its terms of use.
