"""Download the official data and write data/all_funds.parquet (run daily by GitHub Actions).

    python refresh_data.py            # refresh what is stale
    python refresh_data.py --force    # re-download everything
"""
import argparse
import logging
import sys

import fundsdata

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="ignore the local table cache")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        df = fundsdata.refresh(force=args.force)
    except Exception as exc:
        logging.exception("Refresh failed: %s", exc)
        sys.exit(1)
    size = fundsdata.STORE_FILE.stat().st_size / 1e6
    print(f"OK: {len(df):,} rows, {df['fund_id'].nunique():,} funds, file {size:.1f} MB")
