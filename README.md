# IQ Option API

> A Python wrapper for the IQ Option trading platform — binary options, digital options, forex, stocks, commodities, crypto, and ETFs.

## Table of Contents

- [Installation](#installation)
- [Quick Start](#quick-start)
- [Project Structure](#project-structure)
- [Documentation](#documentation)
- [Trading Application](#trading-application)
- [SMS Verification](#sms-verification)
- [OTC Market Switching](#otc-market-switching)
- [Disclaimer](#disclaimer)
- [License](#license)

## Installation

```bash
pip install iqoptionapi
```

Or install from source:

```bash
git clone https://github.com/your-username/iq-machine-learning.git
cd iq-machine-learning
pip install -r requirements.txt
pip install -e .
```

**Dependencies:** `requests`, `websocket-client>=1.6.4`

## Quick Start

```python
from iqoptionapi.stable_api import IQ_Option
import logging

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')

api = IQ_Option("your_email@example.com", "your_password")
connected, reason = api.connect()

if not connected:
    print(f"Connection failed: {reason}")
    exit(1)

# Switch to practice account
api.change_balance("PRACTICE")
print(f"Balance: {api.get_balance()}")

# Check if an asset is open
print("EURUSD open:", api.get_all_open_time()["forex"]["EURUSD"]["open"])

# Place a binary option trade
success, order_id = api.buy(amount=1, active="EURUSD", direction="call", expirations_mode=1)
if success:
    print(f"Trade placed. Order ID: {order_id}")
```

## Project Structure

```
iq-machine-learning/
├── iqoptionapi/                  # Python API wrapper library
│   ├── stable_api.py             # Main entry point
│   ├── http/                     # REST communication
│   └── ws/                       # WebSocket real-time streams
├── iqoption_startup_project/     # Ready-to-run trading application
│   ├── iqoption_startup/
│   │   ├── strategies/           # Bollinger Bands + Martingale
│   │   ├── api/                  # Connection management
│   │   ├── utils/                # Shared helpers
│   │   └── cli.py                # Command-line interface
│   ├── tests/
│   └── examples/
├── docs/                         # Full API reference (MkDocs)
└── tests/                        # Library-level tests
```

## Documentation

Full API reference: https://lu-yi-hsun.github.io/iqoptionapi/

Covered topics: account management, binary options, digital options, forex/stocks/crypto/ETFs, candles/real-time data, and [trading strategies](docs/strategies/).

## Trading Application

`iqoption_startup_project/` is a complete trading application with a CLI, Bollinger Bands strategy, and a Martingale risk simulator. See its [README](iqoption_startup_project/README.md) for setup and usage.

## SMS Verification

When IQ Option requires SMS verification during login, the API handles it automatically:

1. Detects the verification requirement
2. Prompts you to enter the code sent to your phone
3. Submits the code and completes the connection

```python
api = IQ_Option("email", "password")
connected, reason = api.connect()
# If verification is needed, you will be prompted in the terminal
```

## OTC Market Switching

When regular markets are closed, the API can automatically switch to OTC equivalents (e.g., `EURUSD` → `EURUSD-OTC`).

```python
# Enable OTC fallback in logging to see when switching occurs
logging.basicConfig(level=logging.INFO)

api = IQ_Option("email", "password")
api.connect()

# Will auto-switch to EURUSD-OTC if EURUSD is unavailable
success, order_id = api.buy(1, "EURUSD", "call", 1)
```

Supported methods: `buy()`, `buy_digital_spot()`, `buy_by_raw_expirations()`

## Disclaimer

Trading financial instruments involves substantial risk of loss. This project is provided for educational and research purposes only. Past performance does not guarantee future results. Never trade with money you cannot afford to lose.

## License

MIT License — see [LICENSE](LICENSE) for details.
