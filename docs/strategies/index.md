# Trading Strategies

This section documents the trading strategies included in `iqoption_startup_project/`.

All strategy code lives under `iqoption_startup_project/iqoption_startup/strategies/`.

## Available Strategies

| Strategy | Module | Description |
|---|---|---|
| [Bollinger Bands](bollinger-bands.md) | `strategies/bollinger_bands.py` | Signal-based entry using adaptive Bollinger Bands with a scoring system |
| [Martingale](martingale.md) | `strategies/martingale.py` | Interactive simulator for the Martingale position-sizing method |

## Using Strategies via CLI

```bash
cd iqoption_startup_project
python -m iqoption_startup.cli --strategy bollinger
```

See the [startup project README](../../iqoption_startup_project/README.md) for full CLI options.

!!! warning "Risk Warning"
    All trading strategies carry risk of loss. These implementations are for educational and research purposes. Never use real funds without thorough testing on a practice account.
