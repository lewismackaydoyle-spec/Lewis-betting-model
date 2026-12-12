"""Loading 1-minute bars, and synthetic bars for testing the plumbing.

A bar's timestamp is its start time in US/Eastern. The 09:30 bar is the first
bar of the regular session and closes at 09:31.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

ET = "America/New_York"


@dataclass(slots=True)
class Bar:
    ts: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float


def load_csv(path, source_tz=ET):
    """Read a CSV of 1-minute bars. Needs a timestamp column (or date and time
    columns) plus open, high, low, close and optionally volume, in any case.
    `source_tz` is the zone the timestamps are written in, such as "UTC"."""
    df = pd.read_csv(path)
    df.columns = [c.strip().lower() for c in df.columns]
    if "timestamp" in df:
        ts = df["timestamp"]
    elif "datetime" in df:
        ts = df["datetime"]
    elif "date" in df and "time" in df:
        ts = df["date"].astype(str) + " " + df["time"].astype(str)
    else:
        raise ValueError("need a timestamp, datetime, or date and time column")
    ts = pd.to_datetime(ts)
    ts = ts.dt.tz_localize(source_tz) if ts.dt.tz is None else ts
    df.index = ts.dt.tz_convert(ET)
    if "volume" not in df:
        df["volume"] = 0.0
    df = df[["open", "high", "low", "close", "volume"]].astype(float)
    return df[~df.index.duplicated()].sort_index()


def synthetic(days=250, start_price=18000.0, annual_vol=0.22, seed=0, tick=0.25):
    """Random-walk bars from 18:00 the evening before to 16:59, weekdays only.
    Busier at the open and close, quieter overnight. Prices have no edge in them
    by design, so any profit a strategy shows on these is luck."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2024-01-02", periods=days)
    minutes = np.arange(-360, 1020)          # minutes from midnight: 18:00 the day before to 16:59
    tod = minutes % 1440
    w = np.where((tod >= 570) & (tod < 960), 1.5, 0.5)
    w = np.where((tod >= 570) & (tod < 600), 3.0, w)
    w = np.where((tod >= 930) & (tod < 960), 2.0, w)
    w = w / w.sum()
    daily_sd = annual_vol / np.sqrt(252)
    sd = daily_sd * np.sqrt(w)
    rets = rng.standard_normal((days, len(minutes))) * sd
    closes = start_price * np.exp(np.cumsum(rets.ravel()))
    opens = np.concatenate([[start_price], closes[:-1]])
    wick = np.abs(rng.standard_normal(len(closes))) * np.tile(sd, days) * closes * 0.5
    highs = np.maximum(opens, closes) + wick
    lows = np.minimum(opens, closes) - wick[::-1]
    rnd = lambda x: np.round(x / tick) * tick
    idx = pd.DatetimeIndex(
        [d + pd.Timedelta(minutes=int(m)) for d in dates for m in minutes]
    ).tz_localize(ET)
    vol = np.tile(w * 1e6, days)
    return pd.DataFrame(
        {"open": rnd(opens), "high": rnd(highs), "low": rnd(lows),
         "close": rnd(closes), "volume": vol}, index=idx)


def iter_bars(df):
    for ts, o, h, l, c, v in zip(df.index, df["open"].to_numpy(), df["high"].to_numpy(),
                                 df["low"].to_numpy(), df["close"].to_numpy(),
                                 df["volume"].to_numpy()):
        yield Bar(ts.to_pydatetime(), o, h, l, c, v)


def trading_date(ts):
    """The CME session a bar belongs to: bars from 18:00 count toward the next day."""
    return (ts + timedelta(hours=6)).date()
