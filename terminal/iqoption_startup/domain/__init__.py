"""
Domain layer: pure business logic with no I/O dependencies.

Indicators, signal scoring, risk state machines, and session events. Nothing
in this package may import from application, infrastructure, or presentation.
"""
from .events import Event, EventBus, EventType
from .indicators import calculate_bollinger_bands, higher_timeframe_trend, normalize_candles
from .risk import AdaptiveMode, MartingaleManager, SessionLimits, noisy_window_wait
from .signals import SignalResult, analyze_signals

__all__ = [
    "Event", "EventBus", "EventType",
    "calculate_bollinger_bands", "higher_timeframe_trend", "normalize_candles",
    "AdaptiveMode", "MartingaleManager", "SessionLimits", "noisy_window_wait",
    "SignalResult", "analyze_signals",
]
