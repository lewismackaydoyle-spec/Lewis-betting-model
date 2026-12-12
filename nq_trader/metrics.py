"""Summary statistics from a list of trades."""
import math

import pandas as pd


def trades_frame(trades):
    df = pd.DataFrame([t.__dict__ for t in trades])
    if df.empty:
        return df
    df["date"] = pd.to_datetime(df["exit_ts"].map(lambda x: x.date()))
    return df


def summarise(df):
    """One row of headline numbers for a set of trades."""
    if df.empty:
        return {"trades": 0}
    daily = df.groupby("date")["pnl"].sum()
    equity = daily.cumsum()
    dd = (equity - equity.cummax().clip(lower=0)).min()
    wins, losses = df.loc[df.pnl > 0, "pnl"].sum(), -df.loc[df.pnl < 0, "pnl"].sum()
    sharpe = daily.mean() / daily.std() * math.sqrt(252) if len(daily) > 1 and daily.std() else 0.0
    return {
        "trades": len(df),
        "win_rate": round((df.pnl > 0).mean(), 3),
        "avg_trade": round(df.pnl.mean(), 2),
        "total": round(df.pnl.sum(), 2),
        "profit_factor": round(wins / losses, 2) if losses else float("inf"),
        "max_drawdown": round(dd, 2),
        "sharpe": round(sharpe, 2),
    }


def report(df):
    """Per-strategy and combined summaries, plus profit by year."""
    rows = {name: summarise(g) for name, g in df.groupby("strategy")}
    rows["ALL"] = summarise(df)
    by_year = df.pivot_table(index=df["date"].dt.year, columns="strategy",
                             values="pnl", aggfunc="sum").round(0)
    by_year["ALL"] = by_year.sum(axis=1)
    return pd.DataFrame(rows).T, by_year
