# Momentum Score Backtester

A small Python toolkit that ranks S&P 500 (or S&P 400 midcap) stocks by a **volatility-adjusted momentum score** and backtests a simple monthly rotation strategy over the last year.

> **Disclaimer:** This project is for educational and research purposes only. It is not financial advice. Backtested results do not guarantee future performance.

---

## How it works

### The momentum score

For each stock:

```
score = average( 6-month return / volatility , 12-month return / volatility )
```

- **6-month return:** price change over the last 126 trading days
- **12-month return:** price change over the last 252 trading days
- **Volatility:** standard deviation of the last 252 daily returns

Dividing by volatility rewards stocks that rose steadily over stocks that rose wildly.

### The backtest strategy

1. Start with **$1,000**, split equally across the **top 30** ranked stocks at the start date (default: January 2019).
2. **Re-score every month** (last trading day of the month).
3. **Sell** any holding whose rank falls **below 60**.
4. **Replace** each sold stock with the best-ranked stock not currently held, using the sale proceeds.
5. Report total return, annualized return (CAGR), max drawdown and return by calendar year, compared with SPY.

All of these numbers are settings at the top of the scripts and are easy to change.

---

## Project structure

```
.
├── pull_prices.py          # Step 1: download constituents + price history
├── score_momentum.py       # Step 2: compute and rank momentum scores
├── backtest_momentum.py    # Step 3: run the 1-year backtest
├── requirements.txt        # Python dependencies
├── .gitignore              # Ignores data/, .venv/, caches
└── data/                   # Generated outputs (not tracked by git)
```

---

## Setup

Requires Python 3.10 or newer.

```bash
# 1. Create the virtual environment
python -m venv .venv

# 2. Activate it
source .venv/bin/activate          # macOS / Linux
.venv\Scripts\Activate.ps1         # Windows (PowerShell)
.venv\Scripts\activate.bat         # Windows (cmd)

# 3. Install dependencies
pip install -r requirements.txt
```

**Using VS Code?** Press `Ctrl/Cmd + Shift + P`, choose **Python: Select Interpreter**, and pick the one labeled `.venv`.

---

## Usage

Run the three steps in order, with the virtual environment active:

```bash
# 1. Download tickers and daily prices since late 2017 (takes a few minutes)
python pull_prices.py

# 2. Compute and rank momentum scores
python score_momentum.py

# 3. Run the backtest
python backtest_momentum.py
```

The backtest prints a summary like:

```
Period: 2025-12-31 -> 2026-12-18
Start: $1,000.00   End: $1,xxx.xx
Overall return after 1 year: x.xx%
```

---

## Output files

All files are written to `data/` and prefixed with the universe name (e.g. `sp500_`).

| File | Contents |
|---|---|
| `<universe>_tickers.csv` | Index constituents with sector and industry |
| `<universe>_prices.parquet` | Daily adjusted OHLCV prices |
| `<universe>_momentum_scores.csv` | Ranked scores with 6m / 12m returns and volatility |
| `<universe>_backtest_trades.csv` | Every buy and sell: date, ticker, rank, price, value, note |
| `<universe>_backtest_equity.csv` | Daily portfolio value vs. comparison portfolios |
| `<universe>_backtest_chart.png` | Equity curve chart |
| `failed_tickers.txt` | Tickers Yahoo returned no data for |

To see which trades were taken, open `<universe>_backtest_trades.csv`. Rows with note `initial` are the starting 30 stocks, `rank > 60` are sells, and `replacement` are the follow-up buys.

---

## Configuration

| Setting | File | Default | Description |
|---|---|---|---|
| `UNIVERSE` | all three scripts | `"sp500"` | `"sp500"` or `"sp400"`; must match in every file |
| `START_DATE` | `pull_prices.py` | `"2017-10-01"` | First date of price history to download (scores need 1 year of history before the backtest starts) |
| `BACKTEST_START` | `backtest_momentum.py` | `"2019-01-01"` | Backtest start date; set to `None` to test only the last year |
| `START_CASH` | `backtest_momentum.py` | `1000` | Starting portfolio value |
| `N_HOLD` | `backtest_momentum.py` | `30` | Number of stocks bought at the start |
| `SELL_RANK` | `backtest_momentum.py` | `60` | Sell if rank is worse than this |
| `COST_PCT` | `backtest_momentum.py` | `0.0` | Transaction cost per trade side (`0.001` = 0.1%) |

---

## Known limitations

- **Survivorship bias:** the universe is today's index membership, so stocks that were removed or delisted during the test year are missing. Results are likely somewhat optimistic.
- **No costs or slippage** by default, and trades execute at the month-end closing price that generated the signal.
- **One year is one sample.** A single 12-month window shows how the strategy behaved in that market, not whether it works in general.
- **Data source:** prices come from Yahoo Finance via `yfinance`, which is unofficial and can be rate limited or change without notice. If downloads fail, run `pip install --upgrade yfinance` and try again. Constituent lists are scraped from Wikipedia; if that fails, put one ticker per line in a `tickers.txt` file next to the scripts as a fallback.

---

## Ideas for next steps

- Compare different sell thresholds and portfolio sizes
- Add a sector breakdown of the top-ranked stocks
- Backtest over multiple years and rolling windows
- Use point-in-time index membership to remove survivorship bias
