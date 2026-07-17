# Bollinger Bands Strategy

**Module:** `iqoption_startup_project/iqoption_startup/strategies/bollinger_bands.py`

## Overview

A signal-based entry strategy using Bollinger Bands with adaptive parameters and a scoring system to filter low-probability trades. Designed for binary options on short timeframes (1-5 minute expirations).

## Parameters

| Parameter | Default | Adaptive Range | Description |
|---|---|---|---|
| Period | 14 | 7–21 | Moving average window; longer = more stable, fewer signals |
| Std Dev Multiplier | 2.0 | 1.5–3.0 | Band width; lower = tighter bands, more signals |

Parameters are adjusted automatically based on current market volatility (see [Adaptive Parameters](#adaptive-parameters)).

## Signal Logic

Signal generation uses a **scoring system (0–10 scale)** rather than hard conditions, making it more flexible while still filtering noise.

### Score Components

| Factor | Points | Notes |
|---|---|---|
| Trend direction (strong) | +4 | Middle band slope confirmed by 3 methods |
| Trend direction (weak) | +2 | Price action only, slope inconclusive |
| Candle color matches direction | +2 | Bullish candle for CALL, bearish for PUT |
| Reversal pattern detected | +3 | Price crossed band then reversed |
| Middle band touch | −2 | Penalty — indicates indecision |
| Price too close to opposite band | −2 | Penalty — limits profit potential |
| Volume confirmation | +1 | When volume data is available |

A signal is generated when:

- Score ≥ 5/10, **and**
- Signal score is greater than the opposing direction's score

Reversal patterns bypass the threshold and are treated as high-probability setups.

## Trend Detection

Trend is determined by combining three methods:

1. **Slope analysis** — middle band gradient over the last 3 candles
2. **Direction comparison** — latest vs. earliest of the last 3 middle band values
3. **Linear regression** — slope across the last 5 candles

If no clear directional signal from the above, falls back to **price action confirmation**: whether price has been consistently above or below the middle band (≥2 of the last 3 candles).

## Adaptive Parameters

The strategy measures recent volatility (last 10 periods) against historical volatility and adjusts:

- **High volatility** → shorter period (more responsive), lower multiplier (tighter bands)
- **Low volatility** → longer period (more stable), higher multiplier (wider bands)

This allows the strategy to remain calibrated across different market conditions without manual parameter changes.

## Usage

```bash
# Run via CLI
cd iqoption_startup_project
python -m iqoption_startup.cli --strategy bollinger --asset EURUSD --amount 5
```

```python
# Use as a library
from iqoption_startup.strategies.bollinger_bands import analyze_bollinger_bands, calculate_bollinger_bands

candles = api.get_candles("EURUSD", 60, 50, time.time())
upper, middle, lower = calculate_bollinger_bands(candles)
signal = analyze_bollinger_bands(candles, upper, middle, lower)
# signal: "call", "put", or None
```

## Monitoring Metrics

Track these to evaluate and tune performance:

- **Win rate** — percentage of profitable trades
- **Signal frequency** — trades per hour; adjust threshold if too many or too few
- **Parameter logs** — check adapted period/multiplier values at session start
- **Trend detection accuracy** — compare detected trend to outcome

## Risk Warning

This strategy does not guarantee profit. Binary options are high-risk instruments. Always test on a **practice account** before using real funds. Past performance is not indicative of future results.
