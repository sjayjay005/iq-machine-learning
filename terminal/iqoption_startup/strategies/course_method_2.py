"""
"Option Secrets Revealed" Method 2 -- middle-line cross, colour continuation.

Three bars matter:
  1. price closes across the middle band (the SMA)
  2. the NEXT candle must not touch any line -- a clean candle inside the
     envelope
  3. that clean candle's colour picks the direction for the candle after:
     green -> CALL, red -> PUT

MEASURED, flat stake, no martingale:
  2,283 trades   51.1%   (strict: no touch of any line)
  5,781 trades   50.1%   (loose: outer bands only)
Breakeven is 55.6% at an 80% payout, 52.1% at 92%.
"""
from ..application.strategy_port import Param, Signal, register
from ._indicators import bollinger


class CourseMethod2:
    name = "course_method_2"
    description = "Course Method 2 - middle-line cross with no-touch confirmation"

    def params(self):
        return [
            Param("bb_period", 7, "int", label="BB period"),
            Param("bb_std_dev", 3.0, "number", label="BB deviation"),
            Param("strict_middle", True, "bool", label="No-touch includes middle",
                  help="Strict (tested at 51.1%) requires the confirmation "
                       "candle to clear the middle line too, not just the "
                       "outer bands."),
        ]

    def timeframes(self):
        return [120]

    def analyze(self, candles_by_tf, settings):
        candles = candles_by_tf.get(120) or next(iter(candles_by_tf.values()), None)
        period = settings["bb_period"]
        # need the cross candle, its predecessor, and the confirmation candle
        if not candles or len(candles) < period + 3:
            return Signal()

        std_dev = settings["bb_std_dev"]
        confirm = candles[-1]           # the clean candle, just closed
        cross = candles[-2]             # where price crossed the middle
        before = candles[-3]

        # Bands as plotted AT each candle, i.e. including that candle --
        # matching the platform and the configuration these win rates were
        # measured under. Excluding the candle makes the bands lag and
        # changes which crosses and touches register at all.
        bands_cross = bollinger([c["close"] for c in candles[:-1]], period, std_dev)
        bands_confirm = bollinger([c["close"] for c in candles], period, std_dev)
        if bands_cross is None or bands_confirm is None:
            return Signal()
        mid_c = bands_cross[0]
        mid, upper, lower = bands_confirm

        plot = {"close": confirm["close"], "middle_band": mid,
                "upper_band": upper, "lower_band": lower}

        crossed = (before["close"] < mid_c <= cross["close"]) or \
                  (before["close"] > mid_c >= cross["close"])
        if not crossed:
            return Signal(plot=plot)

        touches = confirm["max"] >= upper or confirm["min"] <= lower
        if settings["strict_middle"]:
            touches = touches or (confirm["min"] <= mid <= confirm["max"])
        if touches:
            return Signal(factors={"skipped": "confirmation candle touched a line"},
                          plot=plot)

        if confirm["close"] == confirm["open"]:
            return Signal(factors={"skipped": "doji confirmation candle"}, plot=plot)

        direction = "call" if confirm["close"] > confirm["open"] else "put"
        return Signal(direction, 8,
                      {"cross": "middle line",
                       "confirmation": "green" if direction == "call" else "red"},
                      plot)


register(CourseMethod2())
