# NQ intraday trading bot

Automated intraday trading of Nasdaq-100 futures (MNQ by default, NQ optional),
running several strategies side by side under shared risk limits. One code path
serves both the back-test and the live bot, so the live bot trades exactly what
was tested.

## Status

| Part | State |
|---|---|
| Back-tester with costs, stops, risk limits | Done, tested (`test_engine.py`) |
| 4 strategies | Done, **not yet tested on real NQ data** |
| Automated bot, paper broker, kill switch, logs | Done |
| Historical NQ data | Downloader ready (`fetch_databento.py`); needs the Databento key |
| Real broker connection | Not started (`BrokerAdapter` in `live.py`) |
| Always-on server | Not started |

## Run

    pip install numpy pandas
    python3 test_engine.py                       # engine checks
    python3 backtest.py --synthetic 250          # plumbing check on random-walk bars
    python3 backtest.py --csv data/nq_1min.csv   # real data (US/Eastern timestamps; --tz UTC otherwise)
    python3 live.py --replay data/nq_1min.csv    # bot loop against the paper broker

To stop a running bot at once: `touch KILL` in this folder. It flattens and exits.

## Data

`fetch_databento.py` downloads 1-minute bars of the continuous front-month contract
from Databento (dataset GLBX.MDP3) into `data/` and won't spend more than `--max-cost`.
The API key goes in the cloud environment's network secrets for `hist.databento.com`
(basic auth, key as the username), or in `DATABENTO_API_KEY`.

    python3 fetch_databento.py --cost                 # price check, free
    python3 fetch_databento.py --start 2019-01-01     # download
    python3 backtest.py --csv data/nq_1min.csv --tz UTC

## Strategies (`strategies.py`)

| Name | Idea | Exit |
|---|---|---|
| `orb15` | First close outside the 09:30-09:45 range, once a day | Far side of range; 2R target |
| `vwap2` | Fade moves 2 standard deviations from session VWAP, after 10:00 | Back at VWAP; stop 1.5 SD further |
| `ema20_80` | Fast/slow EMA crossover on 1-minute bars | 3 x ATR trailing stop, or opposite cross |
| `overnight` | First break of the overnight high or low after the open | Overnight midpoint; 1.5R target |

Each one is a small class. Adding a strategy means writing `on_bar()` and adding it to `default_strategies()`.

## Rules the engine enforces (`config.py`)

- Signals made at a bar's close fill at the next bar's open, plus 1 tick of slippage.
- Stops fill at the stop price, or at the open if the price gaps through. If a stop and a target are both touched in one bar, the stop is assumed to fill.
- Commission and fees: $0.85 per side per contract on MNQ, $2.50 on NQ.
- Entries only from 09:30 to 15:30 ET. Every position is closed at 15:55, so nothing is held overnight.
- Daily loss limits: $250 per strategy, $500 for the account. Hitting either stops trading for the day.
- At most 2 contracts held in total.

## Before any real money

1. Back-test on several years of real 1-minute NQ data. Look at the year-by-year
   results, not only the total. Profit concentrated in one year is luck.
2. Discard strategies that don't survive costs. Tune parameters only with
   walk-forward testing: fit on earlier years, test on later ones.
3. Connect a broker's **simulated** account and run the bot unattended for 1-3 months.
   Compare its P&L with what the back-test says it should have made.
4. Go live on 1 MNQ, with the loss limits above set to amounts you can lose.
