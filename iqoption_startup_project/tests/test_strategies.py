"""
Unit tests for indicators and signal scoring.
"""
import unittest
import numpy as np
import pandas as pd

from iqoption_startup.indicators.bollinger import (
    calculate_bollinger_bands, normalize_candles, higher_timeframe_trend,
)
from iqoption_startup.indicators.signals import analyze_signals
from iqoption_startup.strategies.bollinger_bands import analyze_bollinger_bands


def make_candles(closes, base=None):
    """Build candle dicts from a close series (open = previous close)."""
    candles = []
    prev = base if base is not None else closes[0]
    for i, close in enumerate(closes):
        high = max(prev, close) * 1.001
        low = min(prev, close) * 0.999
        candles.append({
            "open": prev, "close": close, "max": high, "min": low,
            "volume": 100 + i, "from": 1000 + i * 120,
        })
        prev = close
    return candles


class TestBollingerBands(unittest.TestCase):

    def test_calculate_bollinger_bands(self):
        closes = [1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7]
        df = calculate_bollinger_bands(make_candles(closes, base=1.0), period=5, std_dev=2)

        for col in ("middle_band", "upper_band", "lower_band"):
            self.assertIn(col, df.columns)

        expected_ma = np.mean(closes[-5:])
        expected_std = np.std(closes[-5:])  # population std
        self.assertAlmostEqual(df["middle_band"].iloc[-1], expected_ma, places=4)
        self.assertAlmostEqual(df["upper_band"].iloc[-1], expected_ma + 2 * expected_std, places=4)
        self.assertAlmostEqual(df["lower_band"].iloc[-1], expected_ma - 2 * expected_std, places=4)

    def test_normalize_candles_renames_api_columns(self):
        df = normalize_candles([{"from": 1000, "open": 1.0, "close": 1.1, "max": 1.2, "min": 0.9}])
        for col in ("timestamp", "high", "low", "datetime"):
            self.assertIn(col, df.columns)

    def test_normalize_candles_substitutes_missing_close(self):
        df = normalize_candles([{"from": 1000, "open": 1.0}])
        self.assertTrue((df["close"] == df["open"]).all())

    def test_adaptive_parameters_stay_in_bounds(self):
        closes = list(1.0 + 0.01 * np.sin(np.arange(30) / 3))
        df = calculate_bollinger_bands(make_candles(closes), period=14, std_dev=2, adaptive=True)
        self.assertGreaterEqual(df.attrs["bb_period"], 7)
        self.assertLessEqual(df.attrs["bb_period"], 21)
        self.assertGreaterEqual(df.attrs["bb_std_dev"], 1.5)
        self.assertLessEqual(df.attrs["bb_std_dev"], 3)

    def test_higher_timeframe_trend(self):
        up = make_candles([1.0 + 0.01 * i for i in range(25)])
        down = make_candles([1.5 - 0.01 * i for i in range(25)])
        self.assertEqual(higher_timeframe_trend(up), "up")
        self.assertEqual(higher_timeframe_trend(down), "down")
        self.assertEqual(higher_timeframe_trend([]), "neutral")


class TestSignalScoring(unittest.TestCase):

    def _df(self, opens, closes, middle, upper, lower):
        return pd.DataFrame({
            "open": opens, "close": closes,
            "middle_band": middle, "upper_band": upper, "lower_band": lower,
        })

    def test_uptrend_green_candle_gives_call(self):
        df = self._df(
            opens=[1.0, 1.1, 1.2, 1.3, 1.4, 1.5],
            closes=[1.1, 1.2, 1.3, 1.4, 1.5, 1.6],
            middle=[1.0, 1.1, 1.2, 1.3, 1.4, 1.5],
            upper=[1.2, 1.3, 1.4, 1.5, 1.6, 1.7],
            lower=[0.8, 0.9, 1.0, 1.1, 1.2, 1.3])
        result = analyze_signals(df, threshold=5)
        self.assertEqual(result.signal, "call")
        self.assertGreaterEqual(result.strength, 5)

    def test_downtrend_red_candle_gives_put(self):
        df = self._df(
            opens=[1.6, 1.5, 1.4, 1.3, 1.2, 1.1],
            closes=[1.5, 1.4, 1.3, 1.2, 1.1, 1.0],
            middle=[1.6, 1.5, 1.4, 1.3, 1.2, 1.1],
            upper=[1.8, 1.7, 1.6, 1.5, 1.4, 1.3],
            lower=[1.4, 1.3, 1.2, 1.1, 1.0, 0.9])
        result = analyze_signals(df, threshold=5)
        self.assertEqual(result.signal, "put")

    def test_flat_market_gives_no_signal(self):
        df = self._df(
            opens=[1.0] * 6, closes=[1.0] * 6, middle=[1.0] * 6,
            upper=[1.2] * 6, lower=[0.8] * 6)
        result = analyze_signals(df, threshold=5)
        self.assertEqual(result.signal, "none")

    def test_threshold_gates_signal(self):
        df = self._df(
            opens=[1.0, 1.1, 1.2, 1.3, 1.4, 1.5],
            closes=[1.1, 1.2, 1.3, 1.4, 1.5, 1.6],
            middle=[1.0, 1.1, 1.2, 1.3, 1.4, 1.5],
            upper=[1.2, 1.3, 1.4, 1.5, 1.6, 1.7],
            lower=[0.8, 0.9, 1.0, 1.1, 1.2, 1.3])
        strong = analyze_signals(df, threshold=5)
        gated = analyze_signals(df, threshold=strong.strength + 1)
        self.assertEqual(gated.signal, "none")

    def test_factors_are_reported(self):
        df = self._df(
            opens=[1.0, 1.1, 1.2, 1.3, 1.4, 1.5],
            closes=[1.1, 1.2, 1.3, 1.4, 1.5, 1.6],
            middle=[1.0, 1.1, 1.2, 1.3, 1.4, 1.5],
            upper=[1.2, 1.3, 1.4, 1.5, 1.6, 1.7],
            lower=[0.8, 0.9, 1.0, 1.1, 1.2, 1.3])
        result = analyze_signals(df, threshold=5)
        names = [name for name, _, _ in result.factors]
        self.assertIn("trend", names)
        self.assertIn("candle color", names)

    def test_backward_compatible_wrapper_returns_tuple(self):
        df = self._df(
            opens=[1.0, 1.1, 1.2, 1.3, 1.4, 1.5],
            closes=[1.1, 1.2, 1.3, 1.4, 1.5, 1.6],
            middle=[1.0, 1.1, 1.2, 1.3, 1.4, 1.5],
            upper=[1.2, 1.3, 1.4, 1.5, 1.6, 1.7],
            lower=[0.8, 0.9, 1.0, 1.1, 1.2, 1.3])
        signal, strength = analyze_bollinger_bands(df)
        self.assertEqual(signal, "call")
        self.assertIsInstance(strength, int)


class TestMartingaleStrategy(unittest.TestCase):

    def test_betting_table_structure(self):
        from iqoption_startup.strategies.martingale import BETTING_TABLE

        for key in ("$1", "$5", "$50", "$300"):
            self.assertIn(key, BETTING_TABLE)
        for level in BETTING_TABLE.values():
            for field in ("level_1_bet", "level_2_bet", "level_1_profit",
                          "level_2_profit_after_covering_loss"):
                self.assertIn(field, level)


if __name__ == "__main__":
    unittest.main()
