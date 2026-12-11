"""Score the back-test: accuracy vs the market, and profit from betting on edges."""
import json
import os

import numpy as np
import pandas as pd

from model import market_prob_over

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "output")


def logloss(p, y):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def prepare(bt: pd.DataFrame) -> pd.DataFrame:
    bt = bt.copy()
    bt["date"] = pd.to_datetime(bt["date"])
    bt["over"] = ((bt["hg"] + bt["ag"]) >= 3).astype(int)
    for k in ["avg", "pin", "max", "avgc", "pinc"]:
        ok = bt[f"{k}_over"].notna() & bt[f"{k}_under"].notna()
        bt.loc[ok, f"mkt_{k}"] = [market_prob_over(o, u) for o, u in
                                  zip(bt.loc[ok, f"{k}_over"], bt.loc[ok, f"{k}_under"])]
    return bt


def bets(bt, p_col, price="avg", min_edge=0.05, max_odds=3.0):
    """One bet per match on whichever side has the bigger edge, at `price` odds."""
    d = bt.dropna(subset=[f"{price}_over", f"{price}_under", p_col]).copy()
    eo = d[p_col] * d[f"{price}_over"] - 1
    eu = (1 - d[p_col]) * d[f"{price}_under"] - 1
    d["side"] = np.where(eo >= eu, "Over", "Under")
    d["edge"] = np.maximum(eo, eu)
    d["odds"] = np.where(d["side"] == "Over", d[f"{price}_over"], d[f"{price}_under"])
    d["won"] = np.where(d["side"] == "Over", d["over"] == 1, d["over"] == 0)
    d = d[(d["edge"] >= min_edge) & (d["odds"] <= max_odds)]
    d["profit"] = np.where(d["won"], d["odds"] - 1, -1.0)   # 1-unit flat stakes
    return d


def summary(b):
    n = len(b)
    return {"bets": n, "profit": round(float(b["profit"].sum()), 1),
            "roi": round(float(b["profit"].mean()) * 100, 2) if n else 0.0,
            "hit": round(float(b["won"].mean()) * 100, 1) if n else 0.0}


def main():
    bt = prepare(pd.read_csv(os.path.join(OUT, "backtest_predictions.csv")))
    both = bt.dropna(subset=["mkt_pin", "mkt_avg"])
    print(f"Matches predicted: {len(bt)}, with odds: {len(both)}")
    print(f"Over 2.5 base rate: {bt['over'].mean():.3f}")
    print("Log loss (lower is better):")
    print(f"  coin flip           {logloss(np.full(len(both), 0.5), both['over']):.4f}")
    print(f"  model               {logloss(both['p_over'], both['over']):.4f}")
    print(f"  market avg          {logloss(both['mkt_avg'], both['over']):.4f}")
    print(f"  Pinnacle            {logloss(both['mkt_pin'], both['over']):.4f}")
    cl = bt.dropna(subset=["mkt_pinc"])
    print(f"  Pinnacle closing    {logloss(cl['mkt_pinc'], cl['over']):.4f}  (n={len(cl)})")

    print("\nFlat 1-unit bets on edge >= threshold:")
    for price in ["avg", "pin", "max"]:
        for e in [0.02, 0.05, 0.10]:
            print(f"  {price:4s} edge>={e:.2f}", summary(bets(bt, "p_over", price, e)))


if __name__ == "__main__":
    main()
