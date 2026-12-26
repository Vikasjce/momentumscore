"""
Backtest of the momentum score strategy.

Rules (edit the settings below to change them):
  - Start with $1,000, split equally across the top 30 ranked stocks.
  - Re-score every month (last trading day of the month).
  - Sell any holding whose rank is worse than 60 (or that can't be scored).
  - Put the proceeds of each sale into the best-ranked stock not already held.
  - Nothing else is traded: no rebalancing of winners/losers, fractional shares allowed.

score = average( 6m return / vol , 12m return / vol ),  vol = std of last 252 daily returns

Needs:  data/<universe>_prices.parquet  (from pull_prices.py)
Writes: data/<universe>_backtest_equity.csv, _backtest_trades.csv, _backtest_yearly.csv, _backtest_chart.png
"""
from pathlib import Path

import numpy as np
import pandas as pd

UNIVERSE = "sp500"   # must match pull_prices.py
BENCHMARK = {"sp500": "SPY", "sp400": "MDY"}[UNIVERSE]
DATA = Path(__file__).resolve().parent / "data"

# ---- settings ---------------------------------------------------------------
START_CASH = 1000.0
N_HOLD = 30            # number of stocks bought at the start
SELL_RANK = 60         # sell if rank is worse than this
BACKTEST_START = "2019-01-01"   # first trading day on/after this date; None = last BACKTEST_DAYS
BACKTEST_DAYS = 252    # only used when BACKTEST_START is None (~1 year)
COST_PCT = 0.0         # transaction cost per trade side, e.g. 0.001 = 0.1%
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
    for k in range(start + 1, len(idx) - 1):           # skip the final day: nothing left to hold
        if idx[k].month != idx[k + 1].month:
            rows.append(k)
    return rows


def max_drawdown(v: pd.Series) -> float:
    return (v / v.cummax() - 1).min()


def calendar_year_returns(v: pd.Series) -> pd.Series:
    """Return for each calendar year (first year starts from the first value)."""
    ends = v.groupby(v.index.year).last()
    starts = ends.shift(1)
    starts.iloc[0] = v.iloc[0]
    return ends / starts - 1


def main():
    long = pd.read_parquet(DATA / f"{UNIVERSE}_prices.parquet")
    px = long.pivot(index="date", columns="ticker", values="close").sort_index()
    px.index = pd.to_datetime(px.index).tz_localize(None)
    px = px.ffill(limit=5).dropna(axis=1, how="all")

    if BACKTEST_START:
        start = int(px.index.searchsorted(pd.Timestamp(BACKTEST_START)))
    else:
        start = len(px) - 1 - BACKTEST_DAYS
    if start < D_12M:
        raise SystemExit(
            f"Not enough history before the start date: need {D_12M} trading days before it, "
            f"have {start}. Set START_DATE earlier in pull_prices.py (e.g. 2017-10-01) and re-pull.")

    # --- initial purchase ----------------------------------------------------
    s0 = scores_at(px, start).sort_values(ascending=False)
    first = list(s0.index[:N_HOLD])
    per = START_CASH / N_HOLD
    shares = {t: per * (1 - COST_PCT) / px.iloc[start][t] for t in first}
    cash = 0.0
    trades = [dict(date=px.index[start], action="BUY", ticker=t, rank=int(s0.index.get_loc(t)) + 1,
                   price=px.iloc[start][t], value=per, note="initial") for t in first]

    rebalance_rows = set(month_end_rows(px, start))
    equity = []

    def last_price(t, i):
        p = px.iloc[i][t]
        return p if np.isfinite(p) else px[t].iloc[:i + 1].dropna().iloc[-1]

    for i in range(start, len(px)):
        d = px.index[i]
        if i in rebalance_rows:
            sc = scores_at(px, i).sort_values(ascending=False)
            rank = {t: r + 1 for r, t in enumerate(sc.index)}
            to_sell = [t for t in list(shares) if rank.get(t, 10**6) > SELL_RANK]
            candidates = [t for t in sc.index if t not in shares]
            for t in to_sell:
                price = last_price(t, i)
                proceeds = shares.pop(t) * price * (1 - COST_PCT)
                trades.append(dict(date=d, action="SELL", ticker=t, rank=rank.get(t, np.nan),
                                   price=price, value=proceeds, note=f"rank > {SELL_RANK}"))
                cash += proceeds
                while candidates and cash > 0:             # replace with best-ranked stock not held
                    n = candidates.pop(0)
                    p = px.iloc[i][n]
                    if not np.isfinite(p):
                        continue
                    shares[n] = proceeds * (1 - COST_PCT) / p
                    cash -= proceeds
                    trades.append(dict(date=d, action="BUY", ticker=n, rank=rank[n],
                                       price=p, value=proceeds, note="replacement"))
                    break
        equity.append((d, cash + sum(q * last_price(t, i) for t, q in shares.items())))

    eq = pd.Series(dict(equity), name="strategy")
    comp = pd.DataFrame({"strategy": eq})

    # --- benchmark -----------------------------------------------------------
    try:
        import yfinance as yf
        m = yf.download(BENCHMARK, start=eq.index[0] - pd.Timedelta(days=5),
                        end=eq.index[-1] + pd.Timedelta(days=1),
                        auto_adjust=True, progress=False)["Close"].squeeze()
        m.index = pd.to_datetime(m.index).tz_localize(None)
        m = m.reindex(eq.index, method="ffill").dropna()
        comp[BENCHMARK] = m / m.iloc[0] * START_CASH
    except Exception as e:
        print(f"(benchmark {BENCHMARK} not downloaded: {type(e).__name__})")

    comp.to_csv(DATA / f"{UNIVERSE}_backtest_equity.csv")
    pd.DataFrame(trades).to_csv(DATA / f"{UNIVERSE}_backtest_trades.csv", index=False)

    # --- summary -------------------------------------------------------------
    years = (eq.index[-1] - eq.index[0]).days / 365.25
    print(f"\nPeriod: {eq.index[0].date()} -> {eq.index[-1].date()}  ({years:.1f} years)")
    print(f"{'':12s}{'end value':>12s}{'total':>10s}{'CAGR':>9s}{'max DD':>9s}")
    for c in comp.columns:
        v = comp[c].dropna()
        tot = v.iloc[-1] / v.iloc[0] - 1
        cagr = (v.iloc[-1] / v.iloc[0]) ** (1 / years) - 1
        print(f"{c:12s}{v.iloc[-1]:12,.2f}{tot:10.1%}{cagr:9.1%}{max_drawdown(v):9.1%}")

    yearly = pd.DataFrame({c: calendar_year_returns(comp[c].dropna()) for c in comp.columns})
    yearly.index.name = "year"
    yearly.to_csv(DATA / f"{UNIVERSE}_backtest_yearly.csv")
    print("\nReturn by calendar year (first and last years are partial):")
    print(yearly.to_string(float_format=lambda x: f"{x:.1%}"))

    tr = pd.DataFrame(trades)
    print(f"\nTrades after start: {(tr['note'] != 'initial').sum()} ({(tr['action'] == 'SELL').sum()} sells)")

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        ax = comp.plot(figsize=(10, 5), title=f"Momentum strategy vs {BENCHMARK} (${START_CASH:,.0f} start)")
        ax.set_ylabel("Portfolio value ($)")
        ax.grid(alpha=0.3)
        plt.tight_layout()
        plt.savefig(DATA / f"{UNIVERSE}_backtest_chart.png", dpi=130)
        print(f"Chart saved to data/{UNIVERSE}_backtest_chart.png")
    except ImportError:
        print("(pip install matplotlib for a chart)")


if __name__ == "__main__":
    main()
