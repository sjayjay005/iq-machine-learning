"""
Unit tests for the backtest replay logic.
"""
import unittest

from iqoption_startup.domain import backtest as bt
from iqoption_startup.domain.backtest import ScanPoint


def point(ts, call, put, entry, expiry_close, asset="X"):
    return ScanPoint(asset=asset, ts=ts, hour=12, call=call, put=put,
                     entry=entry, expiry_close=expiry_close)


class TestEvaluate(unittest.TestCase):

    def test_requires_confirmation_streak(self):
        pts = {"X": [
            point(0, call=8, put=0, entry=1.0, expiry_close=1.1),   # streak 1 — no trade
            point(120, call=8, put=0, entry=1.0, expiry_close=1.1), # streak 2 — trade, win
        ]}
        r = bt.evaluate(pts, threshold=6, confirm=2)
        self.assertEqual(r["trades"], 1)
        self.assertEqual(r["wins"], 1)

    def test_streak_resets_on_direction_flip(self):
        pts = {"X": [
            point(0, call=8, put=0, entry=1.0, expiry_close=1.1),
            point(120, call=0, put=8, entry=1.0, expiry_close=1.1),
            point(240, call=8, put=0, entry=1.0, expiry_close=1.1),
        ]}
        r = bt.evaluate(pts, threshold=6, confirm=2)
        self.assertEqual(r["trades"], 0)

    def test_put_wins_when_price_falls(self):
        pts = {"X": [
            point(0, call=0, put=7, entry=1.0, expiry_close=0.9),
            point(120, call=0, put=7, entry=1.0, expiry_close=0.9),
        ]}
        r = bt.evaluate(pts, threshold=6, confirm=2, payout=0.86)
        self.assertEqual(r["wins"], 1)
        self.assertAlmostEqual(r["pl"], 0.86)

    def test_tie_when_price_unchanged(self):
        pts = {"X": [
            point(0, call=7, put=0, entry=1.0, expiry_close=1.0),
            point(120, call=7, put=0, entry=1.0, expiry_close=1.0),
        ]}
        r = bt.evaluate(pts, threshold=6, confirm=2)
        self.assertEqual(r["ties"], 1)
        self.assertEqual(r["pl"], 0.0)

    def test_threshold_gates_trades(self):
        pts = {"X": [
            point(0, call=6, put=0, entry=1.0, expiry_close=1.1),
            point(120, call=6, put=0, entry=1.0, expiry_close=1.1),
        ]}
        self.assertEqual(bt.evaluate(pts, threshold=6, confirm=2)["trades"], 1)
        self.assertEqual(bt.evaluate(pts, threshold=7, confirm=2)["trades"], 0)

    def test_martingale_escalates_after_strong_loss(self):
        pts = {"X": [
            point(0, call=9, put=0, entry=1.0, expiry_close=0.9),    # streak 1
            point(120, call=9, put=0, entry=1.0, expiry_close=0.9),  # lose $1
            point(240, call=9, put=0, entry=1.0, expiry_close=1.1),  # win at level 2
        ]}
        r = bt.evaluate(pts, threshold=6, confirm=2, martingale=True,
                        martingale_factor=2.5, payout=0.86)
        self.assertEqual(r["trades"], 2)
        amounts = [t["amount"] for t in r["trade_list"]]
        self.assertEqual(amounts, [1.0, 2.5])

    def test_breakeven_math(self):
        self.assertAlmostEqual(bt.breakeven_win_rate(0.86), 53.8)


class TestScan(unittest.TestCase):

    def test_scan_produces_points(self):
        candles = []
        price = 1.0
        for i in range(60):
            nxt = price + (0.001 if i % 3 else -0.0005)
            candles.append({"from": 1000 + i * 120, "open": price, "close": nxt,
                            "max": max(price, nxt) * 1.0001,
                            "min": min(price, nxt) * 0.9999, "volume": 100})
            price = nxt
        points = bt.scan("X", candles, [])
        self.assertEqual(len(points), 60 - bt.WINDOW)
        self.assertTrue(all(p.entry > 0 for p in points))


if __name__ == "__main__":
    unittest.main()
