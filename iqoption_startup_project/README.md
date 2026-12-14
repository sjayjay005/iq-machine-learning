# IQ Option Trading — Bollinger Bands Bot + Dashboard

A structured Python package for automated trading on the IQ Option platform,
with a real-time web dashboard, SQLite trade history, and a built-in demo
simulator so everything can be developed and tested without credentials or
real money.

> **Risk warning:** binary options trading carries a high risk of losing money.
> The default configuration uses the PRACTICE balance. This project is for
> educational purposes — never trade money you cannot afford to lose.

## Architecture

The package follows Clean Architecture: dependencies point inward only
(presentation → application → domain; infrastructure implements the
application's ports).

```
iqoption_startup/
├── config.py                # StrategyConfig / Credentials — every tunable in one place
├── domain/                  # pure business logic, no I/O
│   ├── indicators.py        # candle normalization, adaptive Bollinger Bands
│   ├── signals.py           # multi-factor signal scoring with factor breakdown
│   ├── risk.py              # martingale manager, adaptive defense modes, session limits
│   └── events.py            # typed events + thread-safe EventBus
├── application/             # use cases, depends on domain only
│   ├── ports.py             # BrokerPort — the interface the engine trades through
│   └── engine.py            # TradingEngine — the session loop, stoppable + observable
├── infrastructure/          # adapters for the outside world
│   ├── iqoption/
│   │   ├── connection.py    # IQ Option login with retry
│   │   ├── helpers.py       # availability, balance, candles, payouts, failure tracking
│   │   ├── assets.py        # asset discovery + payout ranking
│   │   ├── trader.py        # unified trade placement (binary/blitz/digital), settlement
│   │   └── broker.py        # IQOptionBroker — BrokerPort adapter over the raw client
│   ├── demo.py              # DemoBroker — simulated market for dry runs (same raw surface)
│   └── store.py             # SQLite persistence (sessions, trades, events, balances)
├── presentation/
│   ├── cli.py               # terminal menu
│   └── web/
│       ├── server.py        # FastAPI: REST + WebSocket + static hosting
│       └── static/          # the dashboard (vanilla JS, hand-rolled SVG charts)
├── strategies/
│   ├── bollinger_bands.py   # composition root + back-compat API + console runner
│   └── martingale.py        # martingale table simulator
└── api/, utils/, cli.py     # thin back-compat shims for the old import paths
```

The engine depends only on `BrokerPort`, so the same session loop runs
against the real IQ Option client or the demo simulator — the composition
root in `strategies/bollinger_bands.py` decides which adapter to inject.
Every step of a session (signals, trades, results, balance, mode changes)
is published to the event bus; subscribers render it (console), persist it
(SQLite store), or stream it (dashboard WebSocket). Everything in `domain/`
is pure and unit-tested.

## Quick start

```bash
pip install -e .
python -m iqoption_startup.presentation.cli
```

Menu options:

1. **Live strategy** — trades your IQ Option account (needs `.env` credentials)
2. **Demo simulation** — the same engine against the built-in simulated market
3. **Web dashboard** — http://127.0.0.1:8000

Or launch the dashboard directly:

```bash
python -m iqoption_startup.presentation.web.server
```

### Credentials (live mode only)

Copy `.env.example` to `.env` and fill in:

```
IQ_OPTION_EMAIL=you@example.com
IQ_OPTION_PASSWORD=secret
DEFAULT_BALANCE_TYPE=PRACTICE   # PRACTICE or REAL
DEFAULT_AMOUNT=1
ALLOW_OTC_TRADING=True
PREFER_FOREX=True
```

IQ Option may require SMS verification on login; the connection module
prompts for the code when needed.

## The dashboard

- **Live** — start/stop sessions, balance curve, win rate, adaptive mode,
  per-asset signal breakdown (which factors scored and why), martingale
  levels, and a real-time event feed over WebSocket.
- **Chart** — candlesticks with the adaptive Bollinger envelope and markers
  where trades were placed.
- **History** — every session and trade, persisted in `data/trading.db`.
- **Analytics** — cumulative P/L, P/L by asset, win rate by hour of day and
  by signal strength.

Demo sessions run accelerated (default 60×), so a full 15-trade session
completes in about a minute.

## The strategy

Signals are scored 0–10 per direction from: middle-band trend (three
methods), candle color, band position, band-reversal patterns, volume,
RSI(14) overbought/oversold, 5-minute higher-timeframe trend, EMA 10/20
bias, engulfing candles, and RSI(7) regular/hidden divergence. A signal
fires at the adaptive threshold (6/10 normally, up to 8/10 after losing
streaks) and requires 2 consecutive confirmations.

Risk controls: per-asset martingale (max level 2, escalates only on strong
signals), per-asset cooldown after 2 straight losses, adaptive defense
modes, a 30% stop-loss floor, a 20% profit target, a max-trades-per-day
cap, and a time filter that avoids the noisy minutes around :00 and :30.

## Using as a library

```python
from iqoption_startup.config import StrategyConfig
from iqoption_startup.strategies.bollinger_bands import build_engine

config = StrategyConfig.from_env(market_type="otc", demo=True, speed=60)
engine, store = build_engine(config)
engine.bus.subscribe(lambda event: print(event.type, event.payload))
engine.start(config)
```

The old helper API still works:

```python
from iqoption_startup.api.connection import connect_to_iqoption
from iqoption_startup.utils.helpers import get_balance, place_binary_option_trade

api = connect_to_iqoption("you@example.com", "secret")
print(get_balance(api, "PRACTICE"))
success, order_id = place_binary_option_trade(api, "EURUSD", 1, "call", 1)
```

## Tests

```bash
python -m unittest discover -s tests
```

Covers indicators, signal scoring, risk state machines, the event bus, the
SQLite store, the demo broker, and an end-to-end accelerated demo session
through the real engine.

## Troubleshooting

- **`ModuleNotFoundError: iqoptionapi.stable_api`** — install the API client:
  `pip install git+https://github.com/Lu-Yi-Hsun/iqoptionapi.git@master`
- **urllib3 / OpenSSL warnings** — urllib3 is pinned below 2.0 for
  compatibility; install via `pip install -e .` to pick up the pin.

## Resources

- [IQ Option API Documentation](https://lu-yi-hsun.github.io/iqoptionapi/)
