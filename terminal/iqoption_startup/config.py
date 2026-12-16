"""
Central configuration for the trading engine.

All tunables live here as a typed dataclass. Values come from environment
variables (loaded from .env) with the same defaults the strategy previously
hardcoded, so behavior is unchanged.
"""
import os
from dataclasses import dataclass, field, asdict
from dotenv import load_dotenv

VALID_MARKET_TYPES = ("otc", "blitz", "digital", "forex")

DEFAULT_OTC_ASSETS = [
    "EURUSD-OTC", "EURGBP-OTC", "USDCHF-OTC", "EURJPY-OTC",
    "NZDUSD-OTC", "GBPUSD-OTC", "GBPCAD-OTC",
]
DEFAULT_FOREX_ASSETS = [
    "EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "EURGBP",
]
DEFAULT_TOP_ASSETS_OTC = [
    ("EURUSD-OTC", 85), ("EURGBP-OTC", 82), ("USDCHF-OTC", 80),
    ("EURJPY-OTC", 78), ("NZDUSD-OTC", 77), ("GBPUSD-OTC", 75),
    ("GBPCAD-OTC", 73),
]
DEFAULT_TOP_ASSETS_FOREX = [
    ("EURUSD", 85), ("GBPUSD", 82), ("USDJPY", 80), ("AUDUSD", 78),
    ("USDCAD", 77), ("USDCHF", 75), ("EURGBP", 73),
]


@dataclass
class Credentials:
    email: str = ""
    password: str = ""

    @classmethod
    def from_env(cls):
        load_dotenv()
        return cls(
            email=os.getenv("IQ_OPTION_EMAIL", ""),
            password=os.getenv("IQ_OPTION_PASSWORD", ""),
        )

    def is_set(self):
        return bool(self.email and self.password)


@dataclass
class StrategyConfig:
    """Every knob of the Bollinger Bands session."""
    market_type: str = "otc"
    balance_type: str = "PRACTICE"
    amount: float = 1.0

    # Which registered strategy to run, plus its per-strategy overrides.
    # Strategies live in strategies/ and are discovered at import time;
    # anything not overridden falls back to the strategy's own defaults.
    strategy: str = "bollinger_bands"
    strategy_params: dict = field(default_factory=dict)

    # Candles / indicators
    timeframe: int = 120          # candle size, seconds
    bb_period: int = 14
    bb_std_dev: float = 2.0
    candle_count: int = 20

    # Session limits
    max_trades: int = 15
    min_payout: float = 70.0
    stop_loss_pct: float = 0.70   # stop when balance <= 70% of start
    profit_target_pct: float = 1.20

    # Martingale
    martingale_factor: float = 2.5
    max_martingale_level: int = 2

    # Signal gating
    base_threshold: int = 6
    confirmation_streak: int = 2
    time_filter_enabled: bool = True

    # Pacing (speed > 1 shrinks every wait — used by demo mode)
    round_wait_seconds: int = 30
    speed: float = 1.0

    # Set True to run against the built-in simulator instead of IQ Option
    demo: bool = False

    def __post_init__(self):
        if self.market_type not in VALID_MARKET_TYPES:
            self.market_type = "otc"
        self.balance_type = "REAL" if str(self.balance_type).upper() == "REAL" else "PRACTICE"

    @property
    def duration(self):
        """Trade duration in minutes, derived from market type."""
        return 1 if self.market_type == "blitz" else 2

    def wait(self, seconds):
        """Scale a wait by the session speed factor."""
        return max(0.0, seconds / max(self.speed, 0.01))

    @classmethod
    def from_env(cls, market_type="otc", **overrides):
        load_dotenv()
        cfg = cls(
            market_type=market_type,
            balance_type=os.getenv("DEFAULT_BALANCE_TYPE", "PRACTICE"),
            amount=float(os.getenv("DEFAULT_AMOUNT", "1")),
        )
        for key, value in overrides.items():
            if hasattr(cfg, key) and value is not None:
                setattr(cfg, key, value)
        cfg.__post_init__()
        return cfg

    def to_dict(self):
        d = asdict(self)
        d["duration"] = self.duration
        return d
