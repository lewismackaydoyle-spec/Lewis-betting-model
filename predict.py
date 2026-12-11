"""Refresh data, price upcoming fixtures, and write the dashboard's data files.

Usage:  python3 predict.py            # download fresh data, then predict
        python3 predict.py --offline  # use the CSVs already in data/
"""
import json
import os
import subprocess
import sys

import numpy as np
import pandas as pd

from evaluate import bets, logloss, prepare, summary
from model import (COUNTRIES, DATA, DIV_NAMES, GoalsModel, load_fixtures,
                   load_results, market_prob_over)

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "output")
SEASON = "2627"
MODEL_EDGE = 0.05      # model's edge needed to flag a pick
BASE = "https://www.football-data.co.uk"


def download():
    divs = [d for ds in COUNTRIES.values() for d in ds]
    urls = [(f"{BASE}/mmz4281/{SEASON}/{d}.csv", f"{d}_{SEASON}.csv") for d in divs]
    urls.append((f"{BASE}/fixtures.csv", "fixtures.csv"))
    for url, name in urls:
        subprocess.run(["curl", "-sSfL", "-o", os.path.join(DATA, name), url], check=True)


def upcoming(results: pd.DataFrame) -> pd.DataFrame:
    fx = load_fixtures()
    today = pd.Timestamp.now().normalize()
    fx = fx[fx["date"] >= today]
    rows = []
    for country, g in fx.groupby("country"):
        m = GoalsModel().fit(results[results["country"] == country], today + pd.Timedelta(days=1))
        for r in g.itertuples():
            p = m.p_over(r.home, r.away)
            if p is None or pd.isna(r.max_over) or pd.isna(r.avg_over):
                continue
            p_mkt = market_prob_over(r.avg_over, r.avg_under)
            e_over, e_under = p[0] * r.max_over - 1, (1 - p[0]) * r.max_under - 1
            side = "Over 2.5" if e_over >= e_under else "Under 2.5"
            edge = max(e_over, e_under)
            rows.append({
                "kickoff": f"{r.date:%Y-%m-%d} {r.time if isinstance(r.time, str) else ''}".strip(),
                "league": DIV_NAMES[r.div],
                "match": f"{r.home} v {r.away}",
                "expected_goals": round(p[1] + p[2], 2),
                "model_p_over": round(p[0], 3),
                "market_p_over": round(p_mkt, 3),
                "best_over_odds": float(r.max_over),
                "best_under_odds": float(r.max_under),
                "model_side": side,
                "model_edge": round(edge, 3),
                "flag": "Model pick" if edge >= MODEL_EDGE else "",
            })
    if not rows:
        return pd.DataFrame(columns=["kickoff", "league", "match"])
    return pd.DataFrame(rows).sort_values(["kickoff", "league", "match"])


def backtest_outputs():
    bt = prepare(pd.read_csv(os.path.join(OUT, "backtest_predictions.csv")))
    bt["p_pin"] = bt["mkt_pin"]
    both = bt.dropna(subset=["mkt_pin", "mkt_avg"])
    accuracy = [
        {"method": "Coin flip (50/50)", "log_loss": logloss(np.full(len(both), .5), both["over"])},
        {"method": "This model", "log_loss": logloss(both["p_over"], both["over"])},
        {"method": "Bookmakers' average price", "log_loss": logloss(both["mkt_avg"], both["over"])},
        {"method": "Pinnacle price", "log_loss": logloss(both["mkt_pin"], both["over"])},
    ]
    for a in accuracy:
        a["log_loss"] = round(a["log_loss"], 4)
        a["matches"] = len(both)

    strategies = {
        "Model picks, average odds": bets(bt, "p_over", "avg", MODEL_EDGE),
        "Model picks, best odds": bets(bt, "p_over", "max", MODEL_EDGE),
        "Line shopping vs Pinnacle": bets(bt, "p_pin", "max", 0.02),
    }
    summ, curve = [], []
    for name, b in strategies.items():
        s = summary(b)
        summ.append({"strategy": name, "bets": s["bets"], "profit_units": s["profit"],
                     "roi_pct": s["roi"], "hit_rate_pct": s["hit"]})
        wk = b.set_index("date")["profit"].resample("W").sum().cumsum()
        curve += [{"week": f"{d:%Y-%m-%d}", "strategy": name, "cum_profit": round(v, 2)}
                  for d, v in wk.items()]
    return accuracy, summ, curve


def write(name, rows, inputs):
    code = [{"label": f, "value": open(os.path.join(HERE, f)).read(), "type": "code", "lang": "python"}
            for f in ["predict.py", "model.py", "evaluate.py", "backtest.py"]]
    meta = code + [{"label": "Input", "value": inputs}]
    with open(os.path.join(OUT, name), "w") as f:
        json.dump({"rows": rows, "meta": meta}, f)


def main():
    if "--offline" not in sys.argv:
        download()
    results = load_results()
    os.makedirs(OUT, exist_ok=True)
    up = upcoming(results)
    src = "football-data.co.uk results 2019/20-2026/27 (top two divisions of England, Spain, Germany, Italy, France)"
    write("upcoming.json", up.to_dict("records"), src + " + fixtures.csv")
    acc, summ, curve = backtest_outputs()
    write("accuracy.json", acc, src + "; walk-forward back-test from July 2021")
    write("strategies.json", summ, src + "; walk-forward back-test from July 2021, 1-unit flat stakes")
    write("profit_curve.json", curve, src + "; walk-forward back-test from July 2021, 1-unit flat stakes")
    print(up.to_string(index=False))
    print(pd.DataFrame(summ).to_string(index=False))


if __name__ == "__main__":
    main()
