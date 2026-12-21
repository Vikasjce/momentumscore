"""
Compute the momentum score for every ticker in the chosen universe.

score = average( 6m return / vol , 12m return / vol )
  vol = std dev of the last 1 year (252) of daily returns

Reads:   data/<universe>_prices.parquet, data/<universe>_tickers.csv  (from pull_prices.py)
Writes:  data/<universe>_momentum_scores.csv  (ranked, highest score first)
"""
from pathlib import Path

import numpy as np
import pandas as pd

UNIVERSE = "sp500"   # must match pull_prices.py
DATA = Path(__file__).resolve().parent / "data"

D_6M = 126    # trading days in ~6 months
D_12M = 252   # trading days in ~12 months / 1 year


def score_one(close: pd.Series) -> dict | None:
    close = close.dropna().sort_index()
    if len(close) < D_12M + 1:          # need 252 returns + the base price for 12m
        return None
    last = close.iloc[-1]
    ret_6m = last / close.iloc[-1 - D_6M] - 1
    ret_12m = last / close.iloc[-1 - D_12M] - 1
    vol = close.pct_change().iloc[-D_12M:].std()   # daily std dev, 1 year
    if not np.isfinite(vol) or vol == 0:
        return None
    s6, s12 = ret_6m / vol, ret_12m / vol
    return {
        "ret_6m": ret_6m,
        "ret_12m": ret_12m,
        "daily_vol_1y": vol,
        "score_6m": s6,
        "score_12m": s12,
        "score": (s6 + s12) / 2,
    }


def main():
    prices = pd.read_parquet(DATA / f"{UNIVERSE}_prices.parquet")
    meta = pd.read_csv(DATA / f"{UNIVERSE}_tickers.csv")

    rows = []
    for ticker, g in prices.groupby("ticker"):
        res = score_one(g.set_index("date")["close"])
        if res:
            rows.append({"ticker": ticker, **res})

    out = (pd.DataFrame(rows)
           .merge(meta, on="ticker", how="left")
           .sort_values("score", ascending=False)
           .reset_index(drop=True))
    out.insert(0, "rank", out.index + 1)
    out.to_csv(DATA / f"{UNIVERSE}_momentum_scores.csv", index=False)

    print(f"Scored {len(out)} tickers")
    print(out[["rank", "ticker", "company", "ret_6m", "ret_12m", "score"]]
          .head(20).to_string(index=False, float_format=lambda x: f"{x:.3f}"))


if __name__ == "__main__":
    main()
