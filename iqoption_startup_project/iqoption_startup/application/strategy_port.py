"""
The strategy interface, and the registry that discovers implementations.

Mirrors how MetaTrader treats Expert Advisors: drop a module into
`strategies/`, and it becomes selectable without the engine knowing it
exists. The engine depends only on StrategyPort -- never on Bollinger
Bands, RSI, or any particular indicator.

A strategy is pure: candles in, a Signal out. It does no I/O, places no
orders, and knows nothing about brokers, martingale or session limits --
those stay in the engine and the risk module. That purity is what lets
the same strategy object run live and inside the backtester.
"""
import importlib
import logging
import pkgutil
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

logger = logging.getLogger(__name__)


@dataclass
class Signal:
    """One strategy's verdict for one asset at one moment."""
    direction: str = "none"          # "call" | "put" | "none"
    strength: int = 0                # 0-10, compared against the threshold
    factors: dict = field(default_factory=dict)   # what scored, and why
    plot: dict = field(default_factory=dict)      # series for the chart

    def to_dict(self):
        return {"signal": self.direction, "strength": self.strength,
                "factors": self.factors, "plot": self.plot}


@dataclass
class Param:
    """A tunable the UI renders and the backtester can sweep."""
    name: str
    default: object
    kind: str = "number"             # number | int | bool | choice
    choices: tuple = ()
    label: str = ""
    help: str = ""


@runtime_checkable
class StrategyPort(Protocol):
    """What the engine needs from any strategy."""

    name: str
    description: str

    def params(self) -> list:
        """Param objects describing this strategy's tunables."""
        ...

    def timeframes(self) -> list:
        """Candle sizes (seconds) to fetch, primary first.

        The engine fetches each and passes them to analyze() keyed by size,
        so a strategy wanting a higher-timeframe filter just asks for it.
        """
        ...

    def analyze(self, candles_by_tf: dict, settings: dict) -> Signal:
        """Score one asset. `candles_by_tf` maps timeframe seconds -> candles
        (oldest first). `settings` holds this strategy's resolved params."""
        ...


# --------------------------------------------------------------- registry

_REGISTRY = {}


def register(strategy):
    """Called by each strategy module at import time."""
    if strategy.name in _REGISTRY:
        logger.warning("strategy %r registered twice; keeping the first",
                       strategy.name)
        return strategy
    _REGISTRY[strategy.name] = strategy
    return strategy


def discover(package=None):
    """Import every module in the strategies package so they self-register.

    Import errors are logged and skipped -- one broken strategy must not
    stop the others loading, exactly as a bad EA does not take down the
    terminal.
    """
    if package is None:
        from .. import strategies as package
    for info in pkgutil.iter_modules(package.__path__):
        if info.name.startswith("_"):
            continue
        try:
            importlib.import_module(f"{package.__name__}.{info.name}")
        except Exception as e:
            logger.error("strategy module %r failed to import: %s",
                         info.name, e)
    return dict(_REGISTRY)


def available():
    """Registered strategies, discovering them first if needed."""
    if not _REGISTRY:
        discover()
    return dict(_REGISTRY)


def get(name):
    """Look up one strategy by name, or None."""
    return available().get(name)


def resolve_settings(strategy, overrides=None):
    """Merge a strategy's declared defaults with user overrides."""
    settings = {p.name: p.default for p in strategy.params()}
    for key, value in (overrides or {}).items():
        if key in settings and value is not None:
            settings[key] = value
    return settings
