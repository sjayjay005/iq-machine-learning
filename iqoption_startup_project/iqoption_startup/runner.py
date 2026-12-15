"""
Composition root: wire a broker adapter, the engine, and the store together,
then run a session in the foreground.

This used to live in strategies/bollinger_bands.py. It moved here when
`strategies/` became a plugin folder -- the way MetaTrader keeps Expert
Advisors in MQL5/Experts/ and the terminal itself elsewhere. Nothing in
`strategies/` wires anything up any more; each module there is a pure
strategy the registry discovers.
"""
import logging

from .config import Credentials, StrategyConfig
from .application.engine import TradingEngine
from .application import strategy_port
from .domain.events import EventType
from .domain.signals import analyze_signals
from .infrastructure.demo import DemoBroker
from .infrastructure.iqoption.broker import IQOptionBroker
from .infrastructure.iqoption.connection import connect_to_iqoption
from .infrastructure.store import Store

logger = logging.getLogger(__name__)

DEFAULT_STRATEGY = "bollinger_bands"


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
    """Wire broker adapter + engine + store. Returns (engine, store)."""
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


def run_strategy(market_type="otc", demo=False, strategy=None):
    """Run a session in the foreground (Ctrl+C to stop).

    `strategy` is a registered strategy name; defaults to bollinger_bands,
    which is what this project ran before strategies became pluggable.
    """
    config = StrategyConfig.from_env(market_type=market_type, demo=demo)
    config.strategy = strategy or getattr(config, "strategy", None) or DEFAULT_STRATEGY

    chosen = strategy_port.get(config.strategy)
    if chosen is None:
        known = ", ".join(sorted(strategy_port.available())) or "(none found)"
        print(f"\nUnknown strategy {config.strategy!r}. Available: {known}")
        return

    # A guard used to sit here refusing every non-digital market on a REAL
    # balance, believing the account could not trade binary/turbo. That was
    # wrong. The orders never reached the broker: buy() calls
    # get_all_open_time(), which hung on endpoints IQ Option had deactivated,
    # so the session timed out and the code inferred a restriction no broker
    # response ever stated. With the maintained client, get_all_open_time()
    # reports 83 open binary and 88 open turbo instruments for this account.
    if demo:
        # Accelerate the simulation so a full session takes about a minute
        config.speed = 60.0
        config.time_filter_enabled = False
        config.round_wait_seconds = 10
        config.balance_type = "PRACTICE"  # simulator money, never label it REAL

    engine, _ = build_engine(config)
    engine.bus.subscribe(console_renderer)

    print(f"\n=== {chosen.description or chosen.name} ===")
    print(f"Strategy: {chosen.name}")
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
