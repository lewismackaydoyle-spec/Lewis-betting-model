"""Walk-forward back-test: refit weekly on past matches only, predict the next week."""
import os
import time

import numpy as np
import pandas as pd

from model import COUNTRIES, GoalsModel, load_results

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output")
START = pd.Timestamp("2021-07-01")


def run(shot_weight: float | None = None, name: str = "backtest_predictions.csv") -> pd.DataFrame:
    df = load_results()
    rows = []
    for country in COUNTRIES:
        cdf = df[df["country"] == country]
        t0 = time.time()
        weeks = pd.date_range(START, cdf["date"].max() + pd.Timedelta(days=7), freq="7D")
        for start in weeks:
            end = start + pd.Timedelta(days=7)
            upcoming = cdf[(cdf["date"] >= start) & (cdf["date"] < end)]
            if upcoming.empty:
                continue
            m = (GoalsModel() if shot_weight is None else GoalsModel(shot_weight)).fit(cdf, start)
            for r in upcoming.itertuples():
                p = m.p_over(r.home, r.away)
                if p is None:
                    continue
                rows.append({**r._asdict(), "p_over": p[0], "xg_home": p[1], "xg_away": p[2]})
    bt = pd.DataFrame(rows).drop(columns="Index")
    os.makedirs(OUT, exist_ok=True)
    bt.to_csv(os.path.join(OUT, name), index=False)
    return bt


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        sw = float(sys.argv[1])
        run(sw, f"bt_sw{sw}.csv")
    else:
        run()
