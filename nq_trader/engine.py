"""Turns strategy signals into positions, fills and profit, with risk limits.

The same Portfolio runs in the back-test and in the live bot: in the back-test
its fills are the simulated result; live, its combined position is what the bot
tells the broker to hold.
"""
from dataclasses import dataclass, field
from datetime import datetime, time
from typing import Optional

from config import Contract, RiskConfig
from data import Bar, trading_date
from strategies import Signal, Strategy


@dataclass
class Trade:
    strategy: str
    side: int
    qty: int
    entry_ts: datetime
    entry: float
    exit_ts: datetime
    exit: float
    pnl: float        # $, after commission
    reason: str


class Book:
    """One strategy's own position and profit."""

    def __init__(self, strategy: Strategy, contract: Contract, risk: RiskConfig):
        self.s, self.c, self.r = strategy, contract, risk
        self.slip = risk.slippage_ticks * contract.tick
        self.pos = 0
        self.entry = self.entry_ts = self.stop = self.take = None
        self.pending: Optional[tuple] = None   # (signal, session it was made in)
        self.trades: list[Trade] = []
        self.session = None
        self.day_realized = 0.0
        self.halted = False
        self.last_close = None

    # -- fills ---------------------------------------------------------------
    def _close(self, price, ts, reason):
        side = 1 if self.pos > 0 else -1
        qty = abs(self.pos)
        pnl = (price - self.entry) * side * qty * self.c.point_value \
            - 2 * qty * self.c.commission_per_side
        self.trades.append(Trade(self.s.name, side, qty, self.entry_ts, self.entry,
                                 ts, price, pnl, reason))
        self.day_realized += pnl
        self.pos, self.entry, self.entry_ts, self.stop, self.take = 0, None, None, None, None

    def _market_exit(self, price, ts, reason):
        if self.pos:
            self._close(price - self.slip if self.pos > 0 else price + self.slip, ts, reason)

    def unrealized(self, price):
        if not self.pos:
            return 0.0
        return (price - self.entry) * self.pos * self.c.point_value

    def day_pnl(self, price):
        return self.day_realized + self.unrealized(price)

    # -- bar handling --------------------------------------------------------
    def entries_allowed(self, t):
        return not self.halted and self.r.entry_start <= t < self.r.last_entry

    def execute_pending(self, bar: Bar, can_open):
        """Fill the signal made at the previous bar's close at this bar's open."""
        if self.pending is None:
            return
        sig, session = self.pending
        self.pending = None
        if session != self.session:
            return                       # made in an earlier session: stale
        target = sig.target * self.r.contracts_per_strategy
        if target == self.pos:
            if sig.stop is not None:
                self.stop = sig.stop
            if sig.take is not None:
                self.take = sig.take
            return
        if self.pos:
            self._market_exit(bar.open, bar.ts, "signal")
        if target and self.entries_allowed(bar.ts.time()) and can_open(target):
            side = 1 if target > 0 else -1
            self.pos = target
            self.entry = bar.open + side * self.slip
            self.entry_ts = bar.ts
            self.stop, self.take = sig.stop, sig.take

    def check_exits(self, bar: Bar):
        """Stop and target orders resting inside the bar. If both are touched in
        the same bar, assume the stop filled first."""
        if not self.pos:
            return
        long = self.pos > 0
        if self.stop is not None:
            hit = bar.low <= self.stop if long else bar.high >= self.stop
            if hit:
                px = min(self.stop, bar.open) if long else max(self.stop, bar.open)
                self._close(px - self.slip if long else px + self.slip, bar.ts, "stop")
                return
        if self.take is not None:
            hit = bar.high > self.take if long else bar.low < self.take
            if hit:
                px = max(self.take, bar.open) if long else min(self.take, bar.open)
                self._close(px, bar.ts, "target")

    def new_session_check(self, bar):
        s = trading_date(bar.ts)
        if s != self.session:
            self.session, self.day_realized, self.halted = s, 0.0, False

    def after_bar(self, bar: Bar):
        """Risk checks at the bar's close, then ask the strategy for a signal."""
        t = bar.ts.time()
        self.last_close = bar.close
        if self.pos and self.day_pnl(bar.close) <= -self.r.strategy_daily_loss:
            self._market_exit(bar.close, bar.ts, "daily loss limit")
            self.pending = None
            self.halted = True
        if self.pos and self.r.flat_time <= t < time(18, 0):
            self._market_exit(bar.close, bar.ts, "end of day")
        sig = self.s.on_bar(bar, self.pos)
        if sig is None:
            return
        side_now = (self.pos > 0) - (self.pos < 0)
        if sig.target and sig.target != side_now and not self.entries_allowed(t):
            if not self.pos:
                return
            sig = Signal(0)              # a reversal outside entry hours just exits
        self.pending = (sig, self.session)

    def intended(self):
        """The position this book will hold after its pending signal fills."""
        if self.pending is None:
            return self.pos
        return self.pending[0].target * self.r.contracts_per_strategy

    def halt_and_flatten(self, bar, reason):
        self._market_exit(bar.close, bar.ts, reason)
        self.pending = None
        self.halted = True


class Portfolio:
    """Several strategies trading side by side under shared account limits."""

    def __init__(self, strategies, contract: Contract, risk: RiskConfig):
        self.books = [Book(s, contract, risk) for s in strategies]
        self.r = risk
        self.session = None
        self.halted = False

    def net_position(self):
        return sum(b.pos for b in self.books)

    def target_position(self):
        """Combined position once pending signals fill: what the live bot holds."""
        t = sum(b.intended() for b in self.books)
        return max(-self.r.max_net_contracts, min(self.r.max_net_contracts, t))

    def on_bar(self, bar: Bar):
        s = trading_date(bar.ts)
        if s != self.session:
            self.session, self.halted = s, False
        for b in self.books:
            b.new_session_check(bar)
            if self.halted:
                b.halted = True
        for b in self.books:
            def can_open(target, b=b):
                return abs(self.net_position() + target) <= self.r.max_net_contracts
            b.execute_pending(bar, can_open)
            b.check_exits(bar)
        for b in self.books:
            b.after_bar(bar)
        if not self.halted and \
                sum(b.day_pnl(bar.close) for b in self.books) <= -self.r.account_daily_loss:
            self.halted = True
            for b in self.books:
                b.halt_and_flatten(bar, "account daily loss limit")

    def trades(self):
        return sorted((t for b in self.books for t in b.trades), key=lambda t: t.exit_ts)
