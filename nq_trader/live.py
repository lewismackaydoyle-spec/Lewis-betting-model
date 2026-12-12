"""The automated trading loop.

Every completed 1-minute bar goes through the same Portfolio the back-test uses.
The bot then sends the broker whatever order brings the account to the
portfolio's combined position. Safety layers, independent of the strategies:

  * a kill switch: create a file named KILL next to this script and the bot
    flattens and exits at the next bar;
  * a broker-side loss limit, measured on the broker's own fills;
  * a hard cap on contracts per order and in total;
  * flat by 15:55 every day, enforced by the engine.

    python3 live.py --replay data/nq_1min.csv     # replay a file through the paper broker
    python3 live.py --replay-synthetic 5          # same, on random-walk bars

Real brokers plug in by implementing Broker and Feed (see BrokerAdapter below).
"""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from config import CONTRACTS, Contract, RiskConfig
from data import Bar, iter_bars, load_csv, synthetic, trading_date
from engine import Portfolio
from strategies import default_strategies

HERE = Path(__file__).parent
KILL = HERE / "KILL"
LOG_DIR = HERE / "logs"


class Broker:
    """What the bot needs from a broker. Quantities are signed contracts."""

    def position(self) -> int: ...
    def market_order(self, qty: int, bar: Bar) -> float: ...   # returns fill price
    def day_pnl(self, bar: Bar) -> float: ...                  # today's P&L, marked at bar close


class PaperBroker(Broker):
    """Fills market orders at the bar's close plus slippage, the way a real
    order sent just after the bar closes would roughly fill."""

    def __init__(self, contract: Contract, slippage_ticks=1):
        self.c, self.slip = contract, slippage_ticks * contract.tick
        self.pos, self.avg = 0, 0.0
        self.realized, self.session = 0.0, None
        self.total_realized = 0.0

    def position(self):
        return self.pos

    def _roll(self, bar):
        s = trading_date(bar.ts)
        if s != self.session:
            self.session, self.realized = s, 0.0

    def _book(self, amount):
        self.realized += amount
        self.total_realized += amount

    def market_order(self, qty, bar):
        self._roll(bar)
        px = bar.close + (self.slip if qty > 0 else -self.slip)
        self._book(-abs(qty) * self.c.commission_per_side)
        new = self.pos + qty
        if self.pos and (self.pos > 0) != (qty > 0):            # reducing or flipping
            closed = min(abs(qty), abs(self.pos))
            self._book(closed * (px - self.avg) * (1 if self.pos > 0 else -1) * self.c.point_value)
            if abs(qty) > abs(self.pos):
                self.avg = px
        else:
            self.avg = (self.avg * abs(self.pos) + px * abs(qty)) / abs(new)
        self.pos = new
        if not self.pos:
            self.avg = 0.0
        return px

    def day_pnl(self, bar):
        self._roll(bar)
        return self.realized + (bar.close - self.avg) * self.pos * self.c.point_value


class BrokerAdapter(Broker):
    """Placeholder for a real futures broker (Interactive Brokers, Tradovate,
    NinjaTrader...). Implement position(), market_order() and day_pnl() with the
    broker's API, plus a Feed that yields completed 1-minute bars. Test it on the
    broker's simulated account before any real money."""

    def __init__(self, *_, **__):
        raise NotImplementedError("no broker connected yet; use the paper broker")


class Bot:
    def __init__(self, broker: Broker, contract: Contract, risk: RiskConfig, log_path: Path,
                 strategies=None, max_order=None):
        self.broker, self.risk = broker, risk
        self.pf = Portfolio(strategies or default_strategies(), contract, risk)
        self.max_order = max_order or risk.max_net_contracts * 2
        self.log = open(log_path, "a")
        self.stopped_session = None

    def record(self, event, bar, **kw):
        self.log.write(json.dumps({"ts": bar.ts.isoformat(), "event": event, **kw}) + "\n")
        self.log.flush()

    def flatten(self, bar, why):
        pos = self.broker.position()
        if pos:
            px = self.broker.market_order(-pos, bar)
            self.record("flatten", bar, qty=-pos, price=px, reason=why)

    def on_bar(self, bar: Bar) -> bool:
        """Handle one completed bar. Returns False when the bot should stop."""
        if KILL.exists():
            self.flatten(bar, "kill switch")
            self.record("stopped", bar, reason="kill switch")
            return False
        self.pf.on_bar(bar)
        session = trading_date(bar.ts)
        if self.stopped_session == session:
            return True
        if self.broker.day_pnl(bar) <= -self.risk.account_daily_loss:
            self.flatten(bar, "broker daily loss limit")
            self.stopped_session = session
            self.record("halted for the day", bar, pnl=self.broker.day_pnl(bar))
            return True
        target = self.pf.target_position()
        delta = target - self.broker.position()
        if delta:
            delta = max(-self.max_order, min(self.max_order, delta))
            px = self.broker.market_order(delta, bar)
            self.record("order", bar, qty=delta, price=px, target=target,
                        books={b.s.name: b.intended() for b in self.pf.books})
        return True


def main():
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--replay", metavar="CSV")
    src.add_argument("--replay-synthetic", type=int, metavar="DAYS")
    ap.add_argument("--tz", default="America/New_York")
    ap.add_argument("--contract", default="MNQ", choices=sorted(CONTRACTS))
    a = ap.parse_args()

    contract, risk = CONTRACTS[a.contract], RiskConfig()
    df = load_csv(a.replay, a.tz) if a.replay else synthetic(a.replay_synthetic, seed=7)
    LOG_DIR.mkdir(exist_ok=True)
    log_path = LOG_DIR / f"paper_{datetime.now():%Y%m%d_%H%M%S}.jsonl"
    broker = PaperBroker(contract, risk.slippage_ticks)
    bot = Bot(broker, contract, risk, log_path)

    for bar in iter_bars(df):
        if not bot.on_bar(bar):
            break
    total = broker.total_realized
    virtual = sum(t.pnl for t in bot.pf.trades())
    print(f"paper broker P&L ${total:,.2f} | strategies' own P&L ${virtual:,.2f} | "
          f"position now {broker.position()} | log {log_path.relative_to(HERE)}")
    print("The gap between the two P&L figures is the cost of netting and of stops "
          "being acted on at bar close instead of resting at the broker.")


if __name__ == "__main__":
    sys.exit(main())
