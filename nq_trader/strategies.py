"""Intraday strategies. Each one sees every completed bar and may return a Signal.

A Signal's target is -1 (short), 0 (flat) or +1 (long), in units of the book's
contract size. The engine fills it at the next bar's open, so a strategy can
never trade on a price it has not seen. Returning None means no change. A
Signal with the current target and a new stop moves the stop.
"""
from dataclasses import dataclass
from datetime import time
from math import sqrt
from typing import Optional

from data import Bar, trading_date

RTH_OPEN, RTH_CLOSE = time(9, 30), time(16, 0)


@dataclass
class Signal:
    target: int
    stop: Optional[float] = None
    take: Optional[float] = None


def in_rth(t):
    return RTH_OPEN <= t < RTH_CLOSE


class Strategy:
    name = "base"

    def on_bar(self, bar: Bar, pos: int) -> Optional[Signal]:
        raise NotImplementedError


class OpeningRangeBreakout(Strategy):
    """Trade the first close outside the first N minutes' range, once a day.
    Stop at the far side of the range, target `r_multiple` times the risk."""

    def __init__(self, minutes=15, r_multiple=2.0):
        self.name = f"orb{minutes}"
        self.minutes, self.r = minutes, r_multiple
        self.day = None

    def on_bar(self, bar, pos):
        t = bar.ts.time()
        if not in_rth(t):
            return None
        d = bar.ts.date()
        if d != self.day:
            self.day, self.hi, self.lo, self.done = d, bar.high, bar.low, False
            return None
        mins = (bar.ts.hour * 60 + bar.ts.minute) - (9 * 60 + 30)
        if mins < self.minutes:
            self.hi, self.lo = max(self.hi, bar.high), min(self.lo, bar.low)
            return None
        if pos or self.done:
            return None
        if bar.close > self.hi:
            self.done = True
            return Signal(1, stop=self.lo, take=bar.close + self.r * (bar.close - self.lo))
        if bar.close < self.lo:
            self.done = True
            return Signal(-1, stop=self.hi, take=bar.close - self.r * (self.hi - bar.close))
        return None


class VWAPReversion(Strategy):
    """Fade stretches of `k` standard deviations from the session VWAP, aiming
    for a return to VWAP. Stop another `stop_k` deviations further away."""

    def __init__(self, k=2.0, stop_k=1.5, start=time(10, 0), max_trades=2):
        self.name = f"vwap{k:g}"
        self.k, self.stop_k, self.start, self.max_trades = k, stop_k, start, max_trades
        self.day = None

    def on_bar(self, bar, pos):
        t = bar.ts.time()
        if not in_rth(t):
            return None
        d = bar.ts.date()
        if d != self.day:
            self.day, self.pv, self.v, self.ss, self.n, self.trades = d, 0.0, 0.0, 0.0, 0, 0
        price = (bar.high + bar.low + bar.close) / 3
        vol = bar.volume or 1.0
        self.pv += price * vol
        self.v += vol
        vwap = self.pv / self.v
        dev = bar.close - vwap
        self.ss += dev * dev
        self.n += 1
        sd = sqrt(self.ss / self.n)
        if pos or t < self.start or self.trades >= self.max_trades or sd == 0:
            return None
        if dev < -self.k * sd:
            self.trades += 1
            return Signal(1, stop=bar.close - self.stop_k * sd, take=vwap)
        if dev > self.k * sd:
            self.trades += 1
            return Signal(-1, stop=bar.close + self.stop_k * sd, take=vwap)
        return None


class TrendEMA(Strategy):
    """Follow crossovers of a fast and slow EMA during the regular session, with
    a trailing stop of `atr_mult` times the average true range."""

    def __init__(self, fast=20, slow=80, atr_n=30, atr_mult=3.0):
        self.name = f"ema{fast}_{slow}"
        self.af, self.as_, self.aa = 2 / (fast + 1), 2 / (slow + 1), 2 / (atr_n + 1)
        self.mult = atr_mult
        self.fast = self.slow = self.atr = self.prev_close = None
        self.stop = None
        self.warm = 0
        self.need = slow

    def on_bar(self, bar, pos):
        c = bar.close
        if self.fast is None:
            self.fast = self.slow = c
            self.atr = bar.high - bar.low
            self.prev_close = c
            return None
        tr = max(bar.high - bar.low, abs(bar.high - self.prev_close), abs(bar.low - self.prev_close))
        self.prev_close = c
        was_above = self.fast > self.slow
        self.fast += self.af * (c - self.fast)
        self.slow += self.as_ * (c - self.slow)
        self.atr += self.aa * (tr - self.atr)
        self.warm += 1
        if self.warm < self.need or not in_rth(bar.ts.time()):
            return None
        above = self.fast > self.slow
        if above != was_above:
            side = 1 if above else -1
            self.stop = c - side * self.mult * self.atr
            return Signal(side, stop=self.stop)
        if pos:
            side = 1 if pos > 0 else -1
            new = c - side * self.mult * self.atr
            if self.stop is None or (new - self.stop) * side > 0:
                self.stop = new
                return Signal(side, stop=new)
        return None


class OvernightBreakout(Strategy):
    """After the open, trade the first break of the overnight (18:00-09:30)
    high or low. Stop at the overnight midpoint, target `r_multiple` times risk."""

    def __init__(self, r_multiple=1.5):
        self.name = "overnight"
        self.r = r_multiple
        self.session = None

    def on_bar(self, bar, pos):
        s = trading_date(bar.ts)
        if s != self.session:
            self.session, self.hi, self.lo, self.done = s, bar.high, bar.low, False
        t = bar.ts.time()
        if not in_rth(t):
            if t < RTH_OPEN or t >= time(18, 0):
                self.hi, self.lo = max(self.hi, bar.high), min(self.lo, bar.low)
            return None
        if pos or self.done:
            return None
        mid = (self.hi + self.lo) / 2
        if bar.close > self.hi:
            self.done = True
            return Signal(1, stop=mid, take=bar.close + self.r * (bar.close - mid))
        if bar.close < self.lo:
            self.done = True
            return Signal(-1, stop=mid, take=bar.close - self.r * (mid - bar.close))
        return None


def default_strategies():
    return [OpeningRangeBreakout(15), VWAPReversion(2.0), TrendEMA(20, 80), OvernightBreakout()]
