"""
Alligator + RSI midline crossover -- momentum / breakout.

Williams Alligator with the Teeth disabled: Lips (SMMA 3, shifted 1)
crossing Jaws (SMMA 10, shifted 5) on median price, confirmed by RSI(10)
on the correct side of 50. Designed for 30-second bars with a 60-second
expiry.

The forward shifts are the subtle part. A plotted value at bar t is the
average computed at t - shift, so reading the plotted series never
consults a value computed after t.

MEASURED, flat stake, 30s bars built from 5s real-forex candles:
  2,720 trades   48.1%   core logic        CI [46.2%, 50.0%]
    649 trades   45.9%   + body filter     CI [42.0%, 49.8%]
Breakeven is 52.1% at a 92% payout. Both arms came in BELOW a coin flip --
the crossover is a lagging signal, and by the time Lips crosses Jaws the
move that caused it has already happened.
"""
from ..application.strategy_port import Param, Signal, register
from ._indicators import median_price, rsi, shift_forward, smma


class AlligatorRSI:
    name = "alligator_rsi"
    description = "Alligator (Lips/Jaws) crossover confirmed by RSI(10) vs 50"

    def params(self):
        return [
            Param("jaws_period", 10, "int", label="Jaws period"),
            Param("jaws_shift", 5, "int", label="Jaws shift"),
            Param("lips_period", 3, "int", label="Lips period"),
            Param("lips_shift", 1, "int", label="Lips shift"),
            Param("rsi_period", 10, "int", label="RSI period"),
            Param("rsi_mid", 50.0, "number", label="RSI midline"),
            Param("body_filter", False, "bool", label="Expanding-body filter",
                  help="Require the signal candle's body to exceed the mean "
                       "of the prior 5. Tested WORSE (45.9%): it enters after "
                       "the impulse has already printed."),
        ]

    def timeframes(self):
        return [30]

    def analyze(self, candles_by_tf, settings):
        candles = candles_by_tf.get(30) or next(iter(candles_by_tf.values()), None)
        warmup = max(settings["jaws_period"] + settings["jaws_shift"],
                     settings["rsi_period"]) + 2
        if not candles or len(candles) < warmup:
            return Signal()

        medians = [median_price(c) for c in candles]
        closes = [c["close"] for c in candles]

        jaws = shift_forward(smma(medians, settings["jaws_period"]),
                             settings["jaws_shift"])
        lips = shift_forward(smma(medians, settings["lips_period"]),
                             settings["lips_shift"])
        rsi_series = rsi(closes, settings["rsi_period"])

        t = len(candles) - 1
        if None in (jaws[t], lips[t], jaws[t - 1], lips[t - 1], rsi_series[t]):
            return Signal()

        plot = {"close": closes[t], "jaws": jaws[t], "lips": lips[t],
                "rsi": rsi_series[t]}
        mid = settings["rsi_mid"]

        bullish = lips[t] > jaws[t] and lips[t - 1] <= jaws[t - 1] and rsi_series[t] > mid
        bearish = lips[t] < jaws[t] and lips[t - 1] >= jaws[t - 1] and rsi_series[t] < mid
        if not (bullish or bearish):
            return Signal(plot=plot)

        if settings["body_filter"]:
            bodies = [abs(c["close"] - c["open"]) for c in candles]
            prior = bodies[max(0, t - 5):t]
            if not prior or bodies[t] <= sum(prior) / len(prior):
                return Signal(factors={"skipped": "body not expanding"}, plot=plot)
            if bullish and closes[t] <= candles[t]["open"]:
                return Signal(factors={"skipped": "bullish cross on a red candle"},
                              plot=plot)
            if bearish and closes[t] >= candles[t]["open"]:
                return Signal(factors={"skipped": "bearish cross on a green candle"},
                              plot=plot)

        direction = "call" if bullish else "put"
        return Signal(direction, 8,
                      {"cross": "lips/jaws",
                       "rsi": round(rsi_series[t], 1)},
                      plot)


register(AlligatorRSI())
