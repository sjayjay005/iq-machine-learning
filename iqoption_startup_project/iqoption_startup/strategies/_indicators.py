"""
Small pure indicator helpers shared by the plugin strategies.

Deliberately dependency-free (no pandas): strategies run inside the engine
loop and inside the backtester over tens of thousands of candles, where the
DataFrame round-trip dominates. domain/indicators.py keeps the pandas
versions the original Bollinger strategy uses.

The leading underscore keeps strategy_port.discover() from treating this as
a strategy module.
"""
import math


def median_price(candle):
    return (candle["max"] + candle["min"]) / 2


def sma(values, period):
    if len(values) < period:
        return None
    return sum(values[-period:]) / period


def pstdev(values, period):
    """Population standard deviation, which is what trading platforms plot."""
    if len(values) < period:
        return None
    window = values[-period:]
    mean = sum(window) / period
    return math.sqrt(sum((v - mean) ** 2 for v in window) / period)


def bollinger(closes, period, std_dev):
    """(middle, upper, lower) from the last `period` closes, or None."""
    mid = sma(closes, period)
    if mid is None:
        return None
    sd = pstdev(closes, period)
    return mid, mid + std_dev * sd, mid - std_dev * sd


def smma(values, period):
    """Wilder-smoothed moving average over the whole series."""
    out = [None] * len(values)
    if len(values) < period:
        return out
    s = sum(values[:period]) / period
    out[period - 1] = s
    for i in range(period, len(values)):
        s = (s * (period - 1) + values[i]) / period
        out[i] = s
    return out


def shift_forward(series, shift):
    """Forward-shift a plotted series: plotted[t] = computed[t - shift].

    The Alligator plots its averages shifted into the future. Reading
    plotted[t] must never consult a value computed after t, or the backtest
    sees the future.
    """
    out = [None] * len(series)
    for t in range(len(series)):
        src = t - shift
        if 0 <= src < len(series):
            out[t] = series[src]
    return out


def rsi(closes, period):
    """Wilder's RSI over the whole series; entries are None until warm."""
    out = [None] * len(closes)
    if len(closes) <= period:
        return out
    gains = losses = 0.0
    for i in range(1, period + 1):
        d = closes[i] - closes[i - 1]
        gains += max(d, 0.0)
        losses += max(-d, 0.0)
    avg_gain, avg_loss = gains / period, losses / period
    out[period] = 100.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)
    for i in range(period + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        avg_gain = (avg_gain * (period - 1) + max(d, 0.0)) / period
        avg_loss = (avg_loss * (period - 1) + max(-d, 0.0)) / period
        out[i] = 100.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)
    return out
