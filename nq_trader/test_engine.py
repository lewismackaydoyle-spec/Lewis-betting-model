"""Checks of fill, stop, cost and risk logic on hand-made bars. Run: python3 test_engine.py"""
from datetime import datetime, time
from zoneinfo import ZoneInfo

from config import MNQ, RiskConfig
from data import Bar
from engine import Portfolio
from strategies import Signal, Strategy

ET = ZoneInfo("America/New_York")


def bar(hh, mm, o, h, l, c, day=3):
    return Bar(datetime(2024, 6, day, hh, mm, tzinfo=ET), o, h, l, c, 1.0)


class Scripted(Strategy):
    """Returns pre-set signals at given times."""
    def __init__(self, plan, name="scripted"):
        self.plan, self.name = plan, name

    def on_bar(self, b, pos):
        return self.plan.get((b.ts.day, b.ts.hour, b.ts.minute))


def run(bars, *strats, risk=None):
    pf = Portfolio(list(strats), MNQ, risk or RiskConfig())
    for b in bars:
        pf.on_bar(b)
    return pf


def test_fills_at_next_open_with_costs():
    pf = run([bar(10, 0, 100, 101, 99, 100),
              bar(10, 1, 102, 103, 101, 102),
              bar(10, 2, 104, 105, 103, 104),
              bar(10, 3, 106, 107, 105, 106)],
             Scripted({(3, 10, 0): Signal(1), (3, 10, 2): Signal(0)}))
    t, = pf.trades()
    assert t.entry == 102.25 and t.exit == 105.75          # 1 tick slippage each way
    assert abs(t.pnl - ((105.75 - 102.25) * 2 - 1.70)) < 1e-9


def test_stop_beats_target_in_same_bar_and_gaps():
    pf = run([bar(10, 0, 100, 100, 100, 100),
              bar(10, 1, 100, 100, 100, 100),
              bar(10, 2, 100, 110, 90, 100)],
             Scripted({(3, 10, 0): Signal(1, stop=95, take=105)}))
    t, = pf.trades()
    assert t.reason == "stop" and t.exit == 94.75
    pf = run([bar(10, 0, 100, 100, 100, 100),
              bar(10, 1, 100, 100, 100, 100),
              bar(10, 2, 90, 91, 89, 90)],                   # gaps through the stop
             Scripted({(3, 10, 0): Signal(1, stop=95)}))
    assert pf.trades()[0].exit == 89.75


def test_flat_at_end_of_day_and_no_late_entries():
    pf = run([bar(15, 0, 100, 100, 100, 100),
              bar(15, 1, 100, 100, 100, 100),
              bar(15, 55, 101, 101, 101, 101),
              bar(15, 56, 101, 101, 101, 101),
              bar(15, 57, 101, 101, 101, 101)],
             Scripted({(3, 15, 0): Signal(1), (3, 15, 56): Signal(1)}))
    t, = pf.trades()
    assert t.reason == "end of day" and t.exit_ts.time() == time(15, 55)
    assert pf.net_position() == 0


def test_stale_signal_dropped_across_sessions():
    pf = run([bar(15, 29, 100, 100, 100, 100, day=3),
              bar(9, 30, 120, 120, 120, 120, day=4)],
             Scripted({(3, 15, 29): Signal(1)}))
    assert pf.net_position() == 0 and not pf.trades()


def test_account_loss_limit_flattens_everyone():
    risk = RiskConfig(strategy_daily_loss=10_000, account_daily_loss=100)
    pf = run([bar(10, 0, 100, 100, 100, 100),
              bar(10, 1, 100, 100, 100, 100),
              bar(10, 2, 70, 70, 70, 70),                    # 2 x 30 pts x $2 = $120 down
              bar(10, 3, 70, 70, 70, 70)],
             Scripted({(3, 10, 0): Signal(1)}, "a"), Scripted({(3, 10, 0): Signal(1), (3, 10, 2): Signal(1)}, "b"),
             risk=risk)
    assert pf.net_position() == 0
    assert {t.reason for t in pf.trades()} == {"account daily loss limit"}


def test_net_position_cap():
    risk = RiskConfig(max_net_contracts=1)
    pf = run([bar(10, 0, 100, 100, 100, 100), bar(10, 1, 100, 100, 100, 100)],
             Scripted({(3, 10, 0): Signal(1)}, "a"), Scripted({(3, 10, 0): Signal(1)}, "b"), risk=risk)
    assert pf.net_position() == 1


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
