"""
Bollinger Bands multi-factor strategy.

The original strategy of this project, now expressed as a plugin. The
scoring itself is untouched -- it still delegates to domain.signals, which
is pure and unit-tested -- so live behaviour is identical to before
strategies became pluggable.

Measured: 50.3% over 12,889 backtested trades (2-minute OTC candles).
Breakeven at an 80% payout is 55.6%.
"""
from ..application.strategy_port import Param, Signal, register
from ..domain.indicators import calculate_bollinger_bands, higher_timeframe_trend
from ..domain.signals import analyze_signals


class BollingerBands:
    name = "bollinger_bands"
    description = "Bollinger Bands multi-factor scoring (trend, RSI, volume, divergence)"

    def params(self):
        return [
            Param("bb_period", 14, "int", label="BB period",
                  help="Lookback for the moving average and standard deviation"),
            Param("bb_std_dev", 2.0, "number", label="BB deviation",
                  help="Standard deviations for the band envelope"),
            Param("adaptive", True, "bool", label="Adaptive bands",
                  help="Widen or tighten the envelope with recent volatility"),
            Param("use_htf", True, "bool", label="5m trend filter",
                  help="Bias scoring with the higher-timeframe trend"),
        ]

    def timeframes(self):
        # primary first; the second is the higher-timeframe filter
        return [120, 300]

    def analyze(self, candles_by_tf, settings):
        primary = candles_by_tf.get(120) or next(iter(candles_by_tf.values()))
        if not primary or len(primary) < 2:
            return Signal()

        df = calculate_bollinger_bands(
            primary,
            period=settings["bb_period"],
            std_dev=settings["bb_std_dev"],
            adaptive=settings["adaptive"],
        )

        htf = "neutral"
        if settings["use_htf"]:
            higher = candles_by_tf.get(300)
            if higher:
                htf = higher_timeframe_trend(
                    higher, settings["bb_period"], settings["bb_std_dev"])

        # threshold=1 so every candidate is scored; the engine applies the
        # adaptive threshold itself, which keeps defence modes in one place.
        result = analyze_signals(df, threshold=1, htf_trend=htf)
        last = df.iloc[-1]

        return Signal(
            direction=result.signal,
            strength=result.strength,
            factors={
                "factors": result.factors,
                "call_strength": result.call_strength,
                "put_strength": result.put_strength,
                "htf_trend": htf,
            },
            plot={
                "close": float(last["close"]),
                "upper_band": float(last["upper_band"]),
                "middle_band": float(last["middle_band"]),
                "lower_band": float(last["lower_band"]),
            },
        )


register(BollingerBands())
