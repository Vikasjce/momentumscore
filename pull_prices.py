"""
Pull index constituents and daily price history (S&P 500 or S&P 400).
Change UNIVERSE below to switch.

Install:  pip install pandas yfinance lxml requests pyarrow
Run:      python pull_prices.py

Outputs (in ./data, prefixed with the universe name):
  <universe>_tickers.csv   - constituent list (ticker, company, sector, industry)
  <universe>_prices.parquet - daily adjusted OHLCV, long format
  failed_tickers.txt  - tickers that returned no data
"""
import time
import traceback
from io import StringIO
from pathlib import Path

import pandas as pd
import requests
import yfinance as yf

UNIVERSE = "sp500"   # "sp500" or "sp400"
WIKI = {
    "sp500": "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
    "sp400": "https://en.wikipedia.org/wiki/List_of_S%26P_400_companies",
}

OUT = Path(__file__).resolve().parent / "data"   # always next to this script
OUT.mkdir(exist_ok=True)

START_DATE = "2017-10-01"   # scores need 1y (252 trading days) of history before the 2019 backtest start
BATCH = 25         # tickers per download call, keeps Yahoo happy


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    df["ticker"] = df["ticker"].astype(str).str.strip().str.replace(".", "-", regex=False)
    return df.drop_duplicates("ticker").reset_index(drop=True)


def from_wikipedia() -> pd.DataFrame:
    url = WIKI[UNIVERSE]
    resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
    resp.raise_for_status()
    df = pd.read_html(StringIO(resp.text))[0]
    df = df.rename(columns={
        "Symbol": "ticker",
        "Security": "company",
        "GICS Sector": "sector",
        "GICS Sub-Industry": "industry",
    })[["ticker", "company", "sector", "industry"]]
    return _clean(df)


def from_text_file() -> pd.DataFrame:
    """Fallback: put one ticker per line in tickers.txt next to this script."""
    f = Path(__file__).resolve().parent / "tickers.txt"
    if not f.exists():
        raise FileNotFoundError(f"{f} not found")
    t = [x.strip() for x in f.read_text().splitlines() if x.strip()]
    return _clean(pd.DataFrame({"ticker": t, "company": "", "sector": "", "industry": ""}))


def get_tickers() -> pd.DataFrame:
    for name, fn in [("Wikipedia", from_wikipedia), ("tickers.txt", from_text_file)]:
        try:
            print(f"Getting tickers from {name} ...")
            df = fn()
            print(f"  OK: {len(df)} tickers")
            return df
        except Exception:
            print(f"  FAILED ({name}):")
            traceback.print_exc()
    raise SystemExit("Could not get a ticker list. See errors above.")


def download_chunk(chunk: list[str], tries: int = 3) -> pd.DataFrame | None:
    for attempt in range(1, tries + 1):
        try:
            raw = yf.download(
                chunk,
                start=START_DATE,
                interval="1d",
                auto_adjust=True,
                group_by="ticker",
                threads=False,      # fewer simultaneous requests = fewer rate limits
                progress=False,
            )
            if raw is not None and not raw.empty:
                return raw
            print(f"  attempt {attempt}: empty result")
        except Exception as e:
            print(f"  attempt {attempt}: {type(e).__name__}: {e}")
        time.sleep(5 * attempt)
    return None


def download_prices(tickers: list[str]) -> pd.DataFrame:
    frames, failed = [], []
    for i in range(0, len(tickers), BATCH):
        chunk = tickers[i:i + BATCH]
        print(f"Downloading {i + 1}-{i + len(chunk)} of {len(tickers)}")
        raw = download_chunk(chunk)
        if raw is None:
            failed.extend(chunk)
            continue
        for t in chunk:
            try:
                d = raw[t].dropna(how="all").copy() if len(chunk) > 1 else raw.dropna(how="all").copy()
            except KeyError:
                d = pd.DataFrame()
            if d.empty:
                failed.append(t)
                continue
            d["ticker"] = t
            frames.append(d.reset_index())
        time.sleep(2)
    (OUT / "failed_tickers.txt").write_text("\n".join(failed))
    print(f"Failed: {len(failed)} of {len(tickers)}")
    if not frames:
        raise SystemExit(
            "No price data came back from Yahoo for any ticker.\n"
            "Try: pip install --upgrade yfinance   then run again (see tips in chat)."
        )
    out = pd.concat(frames, ignore_index=True)
    out.columns = [str(c).lower() for c in out.columns]
    return out


if __name__ == "__main__":
    print(f"Universe: {UNIVERSE}   Saving to: {OUT}")
    constituents = get_tickers()
    constituents.to_csv(OUT / f"{UNIVERSE}_tickers.csv", index=False)
    print(f"{len(constituents)} tickers")

    prices = download_prices(constituents["ticker"].tolist())
    prices.to_parquet(OUT / f"{UNIVERSE}_prices.parquet", index=False)
    print(f"Saved {len(prices):,} rows for {prices['ticker'].nunique()} tickers")
