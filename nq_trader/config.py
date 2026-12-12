"""Contract specs, trading costs and risk limits. All times are US/Eastern."""
from dataclasses import dataclass
from datetime import time


@dataclass(frozen=True)
class Contract:
    symbol: str
    point_value: float          # $ per index point
    tick: float                 # minimum price step
    commission_per_side: float  # $ per contract per side, commission plus exchange fees


MNQ = Contract("MNQ", 2.0, 0.25, 0.85)   # Micro E-mini Nasdaq-100
NQ = Contract("NQ", 20.0, 0.25, 2.50)    # E-mini Nasdaq-100
CONTRACTS = {"MNQ": MNQ, "NQ": NQ}


@dataclass
class RiskConfig:
    contracts_per_strategy: int = 1
    max_net_contracts: int = 2            # cap on the combined position across strategies
    strategy_daily_loss: float = 250.0    # $; a strategy stops for the day after losing this
    account_daily_loss: float = 500.0     # $; everything flattens and stops for the day
    slippage_ticks: int = 1               # per side, on market and stop orders
    entry_start: time = time(9, 30)       # no new positions before this
    last_entry: time = time(15, 30)       # no new positions from this time
    flat_time: time = time(15, 55)        # every position is closed at this bar's close
