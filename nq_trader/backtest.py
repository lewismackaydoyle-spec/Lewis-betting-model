"""Back-test the strategies on 1-minute NQ bars.

    python3 backtest.py --synthetic 120              # random-walk bars, tests the plumbing
    python3 backtest.py --csv data/nq_1min.csv       # real data, timestamps in US/Eastern
    python3 backtest.py --csv data/nq.csv --tz UTC --contract NQ
"""
import argparse
import json
import time as clock
from pathlib import Path

import pandas as pd

from config import CONTRACTS, RiskConfig
from data import iter_bars, load_csv, synthetic
from engine import Portfolio
from metrics import report, trades_frame
from strategies import default_strategies

OUT = Path(__file__).parent / "output"


def run(df, contract="MNQ", risk=None, strategies=None):
    pf = Portfolio(strategies or default_strategies(), CONTRACTS[contract], risk or RiskConfig())
    for bar in iter_bars(df):
        pf.on_bar(bar)
    return trades_frame(pf.trades())


def main():
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--csv")
    src.add_argument("--synthetic", type=int, metavar="DAYS")
    ap.add_argument("--tz", default="America/New_York", help="time zone of the CSV timestamps")
    ap.add_argument("--contract", default="MNQ", choices=sorted(CONTRACTS))
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()

    df = load_csv(a.csv, a.tz) if a.csv else synthetic(a.synthetic, seed=a.seed)
    t0 = clock.time()
    trades = run(df, a.contract)
    print(f"{len(df):,} bars, {df.index[0]:%Y-%m-%d} to {df.index[-1]:%Y-%m-%d}, "
          f"{clock.time() - t0:.1f}s, contract {a.contract}\n")
    if trades.empty:
        print("No trades.")
        return
    summary, by_year = report(trades)
    pd.set_option("display.width", 140)
    print(summary.to_string(), "\n")
    print("Profit by year ($):")
    print(by_year.to_string())
    print("\nExit reasons:")
    print(trades.groupby(["strategy", "reason"]).size().unstack(fill_value=0).to_string())

    OUT.mkdir(exist_ok=True)
    trades.to_csv(OUT / "trades.csv", index=False)
    (OUT / "summary.json").write_text(json.dumps(summary.to_dict(orient="index"), indent=2))
    if a.synthetic:
        print("\nSynthetic random-walk data: these numbers measure costs and luck, not edge.")


if __name__ == "__main__":
    main()
