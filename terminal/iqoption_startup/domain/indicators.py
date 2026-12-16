"""
Bollinger Bands calculation — pure functions, no API or I/O.
"""
import logging
import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

# IQ Option candle payloads vary by endpoint version; normalize to one shape.
_COLUMN_ALIASES = {
    "from": "timestamp",
    "max": "high",
    "min": "low",
}


def normalize_candles(candles):
    """Convert raw candle dicts to a DataFrame with timestamp/open/high/low/close."""
    df = pd.DataFrame(candles)
    df = df.rename(columns={k: v for k, v in _COLUMN_ALIASES.items() if k in df.columns})

    if "timestamp" in df.columns:
        df["datetime"] = pd.to_datetime(df["timestamp"], unit="s")
    else:
        logger.warning("No 'timestamp' column in candle data; using index.")
        df["datetime"] = pd.to_datetime(df.index, unit="s")

    if "close" not in df.columns:
        for substitute in ("open", "high", "low"):
            if substitute in df.columns:
                logger.warning(f"Missing 'close' column; substituting '{substitute}'.")
                df["close"] = df[substitute]
                break
        else:
            logger.error("No usable price column in candle data.")
            df["close"] = 0
    return df


def adapt_parameters(df, period, std_dev):
    """
    Adjust BB parameters to recent volatility: shorter period / tighter bands
    when volatility is elevated, and the reverse when it is quiet.
    """
    returns = df["close"].pct_change().dropna()
    if returns.empty:
        return period, std_dev
    recent = returns.iloc[-10:].std() if len(returns) >= 10 else returns.std()
    historical = returns.std()
    ratio = recent / historical if historical > 0 else 1

    adjusted_period = int(max(7, min(21, period * (1 / ratio))))
    adjusted_std = max(1.5, min(3, std_dev * (1 / ratio)))
    logger.debug(f"Adaptive BB: period {period}->{adjusted_period}, std {std_dev}->{adjusted_std:.2f}")
    return adjusted_period, adjusted_std


def calculate_bollinger_bands(candles, period=14, std_dev=2, adaptive=True):
    """
    Build a DataFrame with middle/upper/lower bands from raw candles.

    Population std (ddof=0) over the rolling window, matching the original
    implementation and unit tests.
    """
    df = normalize_candles(candles)

    if adaptive and len(df) >= 20:
        period, std_dev = adapt_parameters(df, period, std_dev)

    df["middle_band"] = df["close"].rolling(window=period).mean()
    df["std_dev"] = df["close"].rolling(window=period).std(ddof=0)
    df["upper_band"] = df["middle_band"] + (df["std_dev"] * std_dev)
    df["lower_band"] = df["middle_band"] - (df["std_dev"] * std_dev)

    df.attrs["bb_period"] = period
    df.attrs["bb_std_dev"] = std_dev
    return df


def higher_timeframe_trend(candles_5m, period=14, std_dev=2):
    """Trend direction ('up'/'down'/'neutral') from 5-minute candles."""
    if not candles_5m or len(candles_5m) < 5:
        return "neutral"
    df = calculate_bollinger_bands(candles_5m, period, std_dev)
    if len(df) < 3 or df["middle_band"].iloc[-3:].isna().any():
        return "neutral"
    mb = df["middle_band"].iloc[-3:].values
    if mb[2] > mb[0]:
        return "up"
    if mb[2] < mb[0]:
        return "down"
    return "neutral"
