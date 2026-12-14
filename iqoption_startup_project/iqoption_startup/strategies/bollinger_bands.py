"""
Bollinger Bands strategy — composition root, console renderer, and the
backward-compatible public API.

Layers (Clean Architecture):
    domain/          indicators, signal scoring, risk, events (pure)
    application/     TradingEngine use case + BrokerPort
    infrastructure/  IQ Option adapter, demo simulator, SQLite store
    presentation/    CLI and web dashboard

This module wires them together: it builds a BrokerPort (real or demo),
injects it into the engine, and subscribes the store and console renderer.
"""
import logging

from ..config import Credentials, StrategyConfig
from ..application.engine import TradingEngine
from ..domain.events import EventType
from ..domain.indicators import calculate_bollinger_bands  # noqa: F401 (re-export)
from ..domain.signals import analyze_signals
from ..infrastructure.demo import DemoBroker
from ..infrastructure.iqoption.broker import IQOptionBroker
from ..infrastructure.iqoption.connection import connect_to_iqoption
from ..infrastructure.store import Store

logger = logging.getLogger(__name__)


def analyze_bollinger_bands(df, threshold=5, htf_trend="neutral"):
    """Old-style API: returns (signal, strength)."""
    result = analyze_signals(df, threshold=threshold, htf_trend=htf_trend)
    return result.signal, result.strength


def console_renderer(event):
    """EventBus subscriber that prints a readable session narrative."""
    p = event.payload
    if event.type == EventType.STATUS:
        print(p["message"])
    elif event.type == EventType.SIGNAL_CONFIRMED:
        print(f">> {p['asset']}: {p['direction'].upper()} confirmed "
              f"(strength {p['strength']}/10, streak {p['streak']})")
    elif event.type == EventType.TRADE_OPENED:
        print(f">> Trade opened: {p['asset']} {p['direction'].upper()} "
              f"{p['amount']:.2f} (order {p['order_id']})")
    elif event.type == EventType.TRADE_RESULT:
        print(f">> Result: {p['asset']} {p['direction'].upper()} -> "
              f"{p['result'].upper()} ({p['profit']:+.2f})")
    elif event.type == EventType.MODE_CHANGED:
        print(f">> Mode: {p['mode']}")
    elif event.type == EventType.ERROR:
        print(f"!! {p['message']}")


def build_engine(config, store=None):
    """Composition root: wire broker adapter + engine + store. Returns (engine, store)."""
    store = store or Store()

    if config.demo:
        broker = IQOptionBroker(DemoBroker(speed=config.speed))
        broker_factory = lambda: broker
    else:
        creds = Credentials.from_env()

        def broker_factory():
            if not creds.is_set():
                logger.error("IQ_OPTION_EMAIL / IQ_OPTION_PASSWORD not set in .env")
                print("Please create a .env file with your credentials (see .env.example)")
                return None
            client = connect_to_iqoption(creds.email, creds.password, max_retries=3)
            return IQOptionBroker(client) if client else None

    engine = TradingEngine(broker_factory)
    engine.bus.subscribe(store.handle_event)
    return engine, store


def run_strategy(market_type="otc", demo=False):
    """Run a Bollinger Bands session in the foreground (Ctrl+C to stop)."""
    config = StrategyConfig.from_env(market_type=market_type, demo=demo)
    if not demo and config.balance_type == "REAL" and config.market_type != "digital":
        print(f"\nMarket type '{config.market_type}' uses binary/turbo options, which "
              "this REAL account cannot trade — every order gets rejected.")
        print("Pick 'Digital Options' for live trading, or set "
              "DEFAULT_BALANCE_TYPE=PRACTICE in .env to use this market type.")
        return
    if demo:
        # Accelerate the simulation so a full session takes about a minute
        config.speed = 60.0
        config.time_filter_enabled = False
        config.round_wait_seconds = 10
        config.balance_type = "PRACTICE"  # simulator money, never label it REAL
    engine, _ = build_engine(config)
    engine.bus.subscribe(console_renderer)

    print("\n=== Bollinger Bands Strategy ===")
    print(f"Market type: {config.market_type.upper()}"
          + (" (DEMO SIMULATION)" if demo else ""))
    print(f"Timeframe: {config.timeframe}s | Duration: {config.duration}m "
          f"| Max trades: {config.max_trades} | Min payout: {config.min_payout}%")
    print("Press Ctrl+C to stop\n")

    engine.start(config)
    try:
        while engine.running:
            engine._thread.join(timeout=0.5)
    except KeyboardInterrupt:
        print("\nStopping strategy...")
        engine.stop()
        engine._thread.join(timeout=30)

    status = engine.status()
    print("\n=== Strategy Summary ===")
    print(f"Trades: {status.get('trades_today', 0)} | "
          f"{status.get('wins', 0)}W/{status.get('losses', 0)}L/{status.get('ties', 0)}T | "
          f"P/L {status.get('total_pl', 0.0):+.2f}")
    if status.get("balance") is not None:
        print(f"Final balance: {status['balance']}")
