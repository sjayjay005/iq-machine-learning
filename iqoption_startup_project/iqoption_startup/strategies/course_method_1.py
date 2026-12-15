"""
"Option Secrets Revealed" Method 1 -- Bollinger band touch, mean reversion.

Price pierces the outer band, you bet it comes back inside: PUT at the
upper band, CALL at the lower. BB(7, 3) on 2-minute candles, 2-minute
expiry.

Note on the settings: with period 7 and deviation 3, a close can never sit
outside its own band (the maximum is about 2.45 sigma), so only a WICK can
pierce it. A close-based variant produced zero signals across 24,000
candles, which confirms the touch must be read from the high/low.

MEASURED, flat stake, no martingale:
    760 trades   49.7%   (OTC, 2m candles)
    501 trades   51.8%   (with the flat-market filter)
  2,205 trades   50.4%   (real forex, intrabar entry at 5s resolution)
  2,201 trades   52.6%   (real forex, entry at next candle open)
Breakeven is 55.6% at an 80% payout, 52.1% at 92%.
"""
from ..application.strategy_port import Param, Signal, register
from ._indicators import bollinger


class CourseMethod1:
    name = "course_method_1"
    description = "Course Method 1 - Bollinger band touch reversal (BB 7/3)"

    def params(self):
        return [
            Param("bb_period", 7, "int", label="BB period"),
            Param("bb_std_dev", 3.0, "number", label="BB deviation"),
            Param("width_floor", 0.0, "number", label="Min band width",
                  help="Skip when (upper-lower)/middle is below this. "
                       "0 disables. 0.0008 was the tested flat-market filter."),
        ]

    def timeframes(self):
        return [120]

    def analyze(self, candles_by_tf, settings):
        candles = candles_by_tf.get(120) or next(iter(candles_by_tf.values()), None)
        period = settings["bb_period"]
        if not candles or len(candles) < period + 1:
            return Signal()

        # Bands INCLUDE the signal candle, matching the platform's own plot
        # and the configuration these win rates were measured under. The
        # candle's close cannot exceed its own band at period 7 / 3 sigma
        # (the ceiling is ~2.45), but its WICK can -- which is exactly the
        # touch this method trades. Excluding the candle makes the band lag
        # and fires roughly five times as many signals.
        closes = [c["close"] for c in candles]
        bands = bollinger(closes, period, settings["bb_std_dev"])
        if bands is None:
            return Signal()
        mid, upper, lower = bands

        floor = settings["width_floor"]
        if floor and mid and (upper - lower) / mid < floor:
            return Signal(factors={"skipped": "bands too narrow"},
                          plot={"middle_band": mid, "upper_band": upper,
                                "lower_band": lower})

        latest = candles[-1]
        plot = {"close": latest["close"], "middle_band": mid,
                "upper_band": upper, "lower_band": lower}

        if latest["max"] >= upper:
            return Signal("put", 8, {"touched": "upper band"}, plot)
        if latest["min"] <= lower:
            return Signal("call", 8, {"touched": "lower band"}, plot)
        return Signal(plot=plot)


register(CourseMethod1())
