"""
Backtest of the momentum score strategy over the last year.

Rules (edit the settings below to change them):
  - Start with $1,000, split equally across the top 30 ranked stocks.
  - Re-score every month (last trading day of the month).
  - Sell any holding whose rank is worse than 60 (or that can't be scored).
  - Put the proceeds of each sale into the best-ranked stock not already held.
  - Nothing else is traded: no rebalancing of winners/losers, fractional shares allowed.

score = average( 6m return / vol , 12m return / vol ),  vol = std of last 252 daily returns

Needs: data/<universe>_prices.parquet  (from pull_prices.py, 3 years of history)
Writes: data/<universe>_backtest_equity.csv, _backtest_trades.csv, _backtest_chart.png
"""
from pathlib import Path

import numpy as np
import pandas as pd

UNIVERSE = "sp500"   # must match pull_prices.py
BENCHMARK = {"sp500": "SPY", "sp400": "MDY"}[UNIVERSE]
DATA = Path(__file__).resolve().parent / "data"

# ---- settings ---------------------------------------------------------------
START_CASH = 1000.0
N_HOLD = 30          # number of stocks bought at the start
SELL_RANK = 60       # sell if rank is worse than this
BACKTEST_DAYS = 252  # ~1 year of trading days
COST_PCT = 0.0       # transaction cost per trade side, e.g. 0.001 = 0.1%
D_6M, D_12M = 126, 252
# -----------------------------------------------------------------------------


def scores_at(px: pd.DataFrame, i: int) -> pd.Series:
    """Momentum score for every ticker using data up to and including row i."""
    if i < D_12M:
        return pd.Series(dtype=float)
    window = px.iloc[i - D_12M: i + 1]                 # 253 prices -> 252 returns
    rets = window.pct_change().iloc[1:]
    vol = rets.std()
    last = window.iloc[-1]
    r6 = last / px.iloc[i - D_6M] - 1
    r12 = last / px.iloc[i - D_12M] - 1
    ok = window.notna().all() & px.iloc[i - D_6M].notna() & (vol > 0)
    s = ((r6 / vol) + (r12 / vol)) / 2
    return s[ok].dropna()


def month_end_rows(px: pd.DataFrame, start: int) -> list[int]:
    idx = px.index
    rows = []
    for k in range(start + 1, len(idx)):
        last_of_month = (k == len(idx) - 1) or (idx[k].month != idx[k + 1].month)
        if last_of_month and k != len(idx) - 1:        # skip final day: nothing left to hold
            rows.append(k)
    return rows


def max_drawdown(v: pd.Series) -> float:
    return (v / v.cummax() - 1).min()


def main():
    long = pd.read_parquet(DATA / f"{UNIVERSE}_prices.parquet")
    px = long.pivot(index="date", columns="ticker", values="close").sort_index()
    px = px.ffill(limit=5)
    px = px.dropna(axis=1, how="all")

    start = len(px) - 1 - BACKTEST_DAYS
    if start < D_12M:
        raise SystemExit(f"Need at least {D_12M + BACKTEST_DAYS + 1} trading days of prices; "
                         f"have {len(px)}. Set YEARS = 3 in pull_prices.py and re-pull.")

    # --- initial purchase ----------------------------------------------------
    s0 = scores_at(px, start).sort_values(ascending=False)
    first = list(s0.index[:N_HOLD])
    per = START_CASH / N_HOLD
    shares = {t: per * (1 - COST_PCT) / px.iloc[start][t] for t in first}
    cash = 0.0
    trades = [dict(date=px.index[start], action="BUY", ticker=t, rank=int(s0.index.get_loc(t)) + 1,
                   price=px.iloc[start][t], value=per, note="initial") for t in first]
    initial_basket = dict(shares)                       # for the buy-and-hold comparison

    rebalance_rows = set(month_end_rows(px, start))
    equity = []

    for i in range(start, len(px)):
        d = px.index[i]
        if i in rebalance_rows:
            sc = scores_at(px, i).sort_values(ascending=False)
            rank = {t: r + 1 for r, t in enumerate(sc.index)}
            to_sell = [t for t in list(shares) if rank.get(t, 10**6) > SELL_RANK]
            candidates = [t for t in sc.index if t not in shares]
            for t in to_sell:
                price = px.iloc[i][t]
                if not np.isfinite(price):
                    price = px[t].loc[:d].dropna().iloc[-1]
                proceeds = shares.pop(t) * price * (1 - COST_PCT)
                trades.append(dict(date=d, action="SELL", ticker=t, rank=rank.get(t, np.nan),
                                   price=price, value=proceeds, note=f"rank > {SELL_RANK}"))
                cash += proceeds
                # replace with best-ranked stock not currently held
                while candidates and cash > 0:
                    n = candidates.pop(0)
                    p = px.iloc[i][n]
                    if not np.isfinite(p):
                        continue
                    amt = proceeds
                    shares[n] = amt * (1 - COST_PCT) / p
                    cash -= amt
                    trades.append(dict(date=d, action="BUY", ticker=n, rank=rank[n],
                                       price=p, value=amt, note="replacement"))
                    break
        val = cash + sum(q * px.iloc[i][t] if np.isfinite(px.iloc[i][t])
                         else q * px[t].iloc[:i + 1].dropna().iloc[-1]
                         for t, q in shares.items())
        equity.append((d, val))

    eq = pd.Series(dict(equity), name="strategy")
    sub = px.iloc[start:]

    # --- comparisons ---------------------------------------------------------
    hold30 = sum(q * sub[t] for t, q in initial_basket.items())
    eq_all = (sub / sub.iloc[0]).mean(axis=1) * START_CASH   # equal-weight all tickers, buy & hold
    comp = pd.DataFrame({"strategy": eq, "buy_hold_initial_30": hold30,
                         "equal_weight_all": eq_all})
    try:
        import yfinance as yf
        m = yf.download(BENCHMARK, start=eq.index[0], end=eq.index[-1] + pd.Timedelta(days=1),
                        auto_adjust=True, progress=False)["Close"].squeeze()
        comp[f"{BENCHMARK}_etf"] = m / m.iloc[0] * START_CASH
    except Exception:
        pass

    comp.to_csv(DATA / f"{UNIVERSE}_backtest_equity.csv")
    pd.DataFrame(trades).to_csv(DATA / f"{UNIVERSE}_backtest_trades.csv", index=False)

    # --- summary -------------------------------------------------------------
    end_val = eq.iloc[-1]
    total_ret = end_val / START_CASH - 1
    print(f"\nPeriod: {eq.index[0].date()} -> {eq.index[-1].date()}")
    print(f"Start: ${START_CASH:,.2f}   End: ${end_val:,.2f}")
    print(f"Overall return after 1 year: {total_ret:.2%}\n")

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        ax = comp.plot(figsize=(10, 5), title="Momentum strategy vs comparisons ($1,000 start)")
        ax.set_ylabel("Portfolio value ($)")
        ax.grid(alpha=0.3)
        plt.tight_layout()
        plt.savefig(DATA / f"{UNIVERSE}_backtest_chart.png", dpi=130)
        print(f"Chart saved to data/{UNIVERSE}_backtest_chart.png")
    except ImportError:
        print("(pip install matplotlib for a chart)")


if __name__ == "__main__":
    main()
