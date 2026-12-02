# Deploying to Streamlit Community Cloud (free, about 15 minutes)

You need a free GitHub account and a free Streamlit Community Cloud account (sign in with GitHub).

## 1. Put the code on GitHub
1. On github.com click **New repository**, name it e.g. `israeli-fund-compare`, **Public**, no README.
2. In Terminal, inside this folder:
   ```bash
   pip install -r requirements.txt
   python refresh_data.py            # creates data/all_funds.parquet (run from Israel works for sure)
   git init && git add . && git commit -m "Israeli fund compare"
   git branch -M main
   git remote add origin https://github.com/<your-user>/israeli-fund-compare.git
   git push -u origin main
   ```
   (Or upload the files with **Add file → Upload files** on github.com, keeping the folder structure,
   including the hidden `.github` and `.streamlit` folders.)

## 2. Turn on the daily data refresh
1. Repo **Settings → Actions → General → Workflow permissions** → choose **Read and write permissions** → Save.
2. **Actions** tab → *Refresh fund data* → **Run workflow** once to check it works (2-4 minutes).
   It then runs every morning and commits new data only through the bot.
   If the run fails because data.gov.il refuses GitHub's servers, just run `python refresh_data.py`
   on your Mac now and then and push; the app also refreshes by itself when the data is over 3 days old.

## 3. Create the app
1. Go to https://share.streamlit.io → **Create app → Deploy a public app from GitHub**.
2. Repository: `<your-user>/israeli-fund-compare`, branch `main`, main file `streamlit_app.py`.
3. **Advanced settings**: Python 3.11. Under **Secrets** paste your links, for example:
   ```toml
   BMC_URL = "https://www.buymeacoffee.com/your-name"
   PATREON_URL = "https://www.patreon.com/your-name"
   ```
4. Pick a custom subdomain (e.g. `israeli-funds.streamlit.app`) and **Deploy**.

Free Community Cloud apps go to sleep after a few days without visitors and wake on the next visit (about 30 s).
