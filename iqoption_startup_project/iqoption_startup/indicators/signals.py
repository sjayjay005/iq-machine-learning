"""
Signal scoring for the Bollinger Bands strategy — pure functions, no API or I/O.

Each factor contributes points toward a CALL or PUT score (0-10 scale); a
signal fires when a side reaches the threshold and beats the other side.
The factor breakdown is preserved on the result so callers (console, dashboard)
can show why a signal fired.
"""
import logging
from dataclasses import dataclass, field

import numpy as np

logger = logging.getLogger(__name__)

REQUIRED_COLUMNS = ("open", "close", "middle_band", "upper_band", "lower_band")


@dataclass
class SignalResult:
    signal: str = "none"          # "call" | "put" | "none"
    call_strength: int = 0
    put_strength: int = 0
    threshold: int = 5
    factors: list = field(default_factory=list)  # [(name, call_pts, put_pts), ...]

    @property
    def strength(self):
        if self.signal == "call":
            return self.call_strength
        if self.signal == "put":
            return self.put_strength
        return 0

    def to_dict(self):
        return {
            "signal": self.signal,
            "strength": self.strength,
            "call_strength": self.call_strength,
            "put_strength": self.put_strength,
            "threshold": self.threshold,
            "factors": [
                {"name": name, "call": call_pts, "put": put_pts}
                for name, call_pts, put_pts in self.factors
            ],
        }


def _wilder_rsi(closes, period):
    delta = closes.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def analyze_signals(df, threshold=5, htf_trend="neutral"):
    """
    Score the latest candle and return a SignalResult.

    Args:
        df: DataFrame from calculate_bollinger_bands
        threshold: minimum strength for a signal to fire
        htf_trend: higher-timeframe trend ("up"/"down"/"neutral")
    """
    result = SignalResult(threshold=threshold)

    if len(df) < 3:
        return result
    for col in REQUIRED_COLUMNS:
        if col not in df.columns:
            logger.error(f"Required column '{col}' missing from DataFrame.")
            return result

    last = df.iloc[-1]
    prev = df.iloc[-2]

    is_green = last["close"] > last["open"]
    is_red = last["close"] < last["open"]

    body_high = max(last["open"], last["close"])
    body_low = min(last["open"], last["close"])
    touches_middle = body_low <= last["middle_band"] <= body_high

    # Trend: strict slope, overall direction, and linear regression combined
    mb = df["middle_band"].iloc[-3:].values
    strict_up = mb[2] > mb[1] > mb[0]
    strict_down = mb[2] < mb[1] < mb[0]
    overall_up = mb[2] > mb[0]
    overall_down = mb[2] < mb[0]

    n = min(5, len(df))
    slope, _ = np.polyfit(np.arange(n), df["middle_band"].iloc[-n:].values, 1)

    uptrend = strict_up or (overall_up and slope > 0.0001)
    downtrend = strict_down or (overall_down and slope < -0.0001)

    if not (uptrend or downtrend):
        above = sum(df["close"].iloc[-3:] > df["middle_band"].iloc[-3:]) >= 2
        below = sum(df["close"].iloc[-3:] < df["middle_band"].iloc[-3:]) >= 2
        uptrend = uptrend or above
        downtrend = downtrend or below

    near_upper = last["close"] > (last["middle_band"] + 0.7 * (last["upper_band"] - last["middle_band"]))
    near_lower = last["close"] < (last["middle_band"] - 0.7 * (last["middle_band"] - last["lower_band"]))

    reversal_up = prev["close"] < prev["lower_band"] and last["close"] > last["open"]
    reversal_down = prev["close"] > prev["upper_band"] and last["close"] < last["open"]

    call, put = 0, 0

    def factor(name, call_pts=0, put_pts=0):
        nonlocal call, put
        if call_pts or put_pts:
            call += call_pts
            put += put_pts
            result.factors.append((name, call_pts, put_pts))

    factor("trend", 4 if uptrend else 0, 4 if downtrend else 0)
    factor("candle color", 2 if is_green else 0, 2 if is_red else 0)
    if touches_middle:
        factor("touches middle band", -2, -2)
    factor("band position", -2 if near_upper else 0, -2 if near_lower else 0)
    factor("band reversal", 3 if reversal_up else 0, 3 if reversal_down else 0)

    if "volume" in df.columns:
        v = df["volume"].iloc[-3:].values
        if v[2] > v[1] > v[0]:
            factor("rising volume", 1 if is_green else 0, 1 if is_red else 0)

    # RSI(14) overbought/oversold
    if len(df) >= 15:
        rsi = _wilder_rsi(df["close"], 14).iloc[-1]
        if not np.isnan(rsi):
            if rsi < 40:
                factor(f"RSI(14)={rsi:.0f} oversold", 2, -1)
            elif rsi > 60:
                factor(f"RSI(14)={rsi:.0f} overbought", -1, 2)

    # Higher timeframe confirmation
    if htf_trend == "up":
        factor("5m trend up", 2, -1)
    elif htf_trend == "down":
        factor("5m trend down", -1, 2)

    # EMA 10/20 momentum bias
    ema10 = df["close"].ewm(span=10, adjust=False).mean().iloc[-1]
    ema20 = df["close"].ewm(span=20, adjust=False).mean().iloc[-1]
    if ema10 > ema20:
        factor("EMA10>EMA20", 2, -1)
    elif ema10 < ema20:
        factor("EMA10<EMA20", -1, 2)

    # Engulfing candlestick
    if len(df) >= 2 and all(c in df.columns for c in ("open", "high", "low", "close")):
        c, p = df.iloc[-1], df.iloc[-2]
        c_range, p_range = c["high"] - c["low"], p["high"] - p["low"]
        if c_range > 0 and p_range > 0:
            engulfs = c_range >= 0.9 * p_range and abs(c["close"] - c["open"]) / c_range >= 0.3
            if engulfs:
                if c["close"] > c["open"] and p["close"] < p["open"]:
                    factor("bullish engulfing", 2, 0)
                elif c["close"] < c["open"] and p["close"] > p["open"]:
                    factor("bearish engulfing", 0, 2)

    # RSI(7) divergence — regular and hidden
    if len(df) >= 14:
        rsi7 = _wilder_rsi(df["close"], 7).values
        pw = df["close"].iloc[-7:].values
        rw = rsi7[-7:]
        mid = 3
        oi_hi, oi_lo = int(np.argmax(pw[:mid])), int(np.argmin(pw[:mid]))
        ni_hi, ni_lo = int(np.argmax(pw[mid:])) + mid, int(np.argmin(pw[mid:])) + mid
        if pw[ni_lo] < pw[oi_lo] and rw[ni_lo] > rw[oi_lo]:
            factor("RSI(7) bullish divergence", 3, 0)
        if pw[ni_lo] > pw[oi_lo] and rw[ni_lo] < rw[oi_lo]:
            factor("RSI(7) hidden bullish divergence", 3, 0)
        if pw[ni_hi] > pw[oi_hi] and rw[ni_hi] < rw[oi_hi]:
            factor("RSI(7) bearish divergence", 0, 3)
        if pw[ni_hi] < pw[oi_hi] and rw[ni_hi] > rw[oi_hi]:
            factor("RSI(7) hidden bearish divergence", 0, 3)

    result.call_strength = call
    result.put_strength = put
    logger.debug(f"Signal strengths - CALL: {call}, PUT: {put} (threshold {threshold})")

    if call >= threshold and call > put:
        result.signal = "call"
    elif put >= threshold and put > call:
        result.signal = "put"
    # Band-reversal tiebreakers: fire even when the scores tie
    elif reversal_up and call >= threshold:
        result.signal = "call"
    elif reversal_down and put >= threshold:
        result.signal = "put"

    return result
