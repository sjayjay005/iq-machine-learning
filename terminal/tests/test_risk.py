"""
Unit tests for risk management: martingale, adaptive modes, limits, time filter.
"""
import unittest
from datetime import datetime

from iqoption_startup.domain.risk import (
    AdaptiveMode, MartingaleManager, SessionLimits, noisy_window_wait,
)


class TestAdaptiveMode(unittest.TestCase):

    def test_threshold_escalation(self):
        mode = AdaptiveMode()
        self.assertEqual(mode.threshold, 6)
        mode.record_round(wins=0, losses=2)
        self.assertEqual(mode.threshold, 6)   # Cautious
        mode.record_round(wins=0, losses=2)
        self.assertEqual(mode.threshold, 7)   # Defense
        mode.record_round(wins=0, losses=2)
        self.assertEqual(mode.threshold, 8)   # High-Defense
        self.assertTrue(mode.martingale_paused)

    def test_win_round_resets_streak(self):
        mode = AdaptiveMode()
        mode.record_round(0, 2)
        mode.record_round(0, 2)
        ended = mode.record_round(2, 0)
        self.assertEqual(ended, 2)
        self.assertEqual(mode.consecutive_loss_rounds, 0)
        self.assertEqual(mode.threshold, 6)

    def test_cooldown_cadence(self):
        mode = AdaptiveMode(consecutive_loss_rounds=3)
        self.assertTrue(mode.wants_cooldown)
        mode.consecutive_loss_rounds = 4
        self.assertFalse(mode.wants_cooldown)
        mode.consecutive_loss_rounds = 5
        self.assertTrue(mode.wants_cooldown)


class TestMartingaleManager(unittest.TestCase):

    def make(self):
        return MartingaleManager(base_amount=10, factor=2.5, max_level=2)

    def test_escalates_on_strong_signal_loss(self):
        m = self.make()
        m.ensure_tracked("EURUSD")
        update = m.record_loss("EURUSD", signal_strength=8, defense_mode_paused=False)
        self.assertEqual(update["action"], "escalated")
        self.assertEqual(update["level"], 2)
        self.assertEqual(m.amount_for("EURUSD"), 25.0)

    def test_weak_signal_resets_instead_of_escalating(self):
        m = self.make()
        m.ensure_tracked("EURUSD")
        update = m.record_loss("EURUSD", signal_strength=6, defense_mode_paused=False)
        self.assertEqual(update["action"], "weak_signal_reset")
        self.assertEqual(m.amount_for("EURUSD"), 10)

    def test_defense_mode_pauses_escalation(self):
        m = self.make()
        m.ensure_tracked("EURUSD")
        update = m.record_loss("EURUSD", signal_strength=9, defense_mode_paused=True)
        self.assertEqual(update["action"], "paused")
        self.assertEqual(m.amount_for("EURUSD"), 10)

    def test_two_consecutive_losses_reset_and_cooldown(self):
        m = self.make()
        m.ensure_tracked("EURUSD")
        m.record_loss("EURUSD", 9, False)
        update = m.record_loss("EURUSD", 9, False)
        self.assertEqual(update["action"], "loss_cap_reset")
        self.assertTrue(m.on_cooldown("EURUSD"))
        self.assertEqual(m.amount_for("EURUSD"), 10)

    def test_win_resets_everything(self):
        m = self.make()
        m.ensure_tracked("EURUSD")
        m.record_loss("EURUSD", 9, False)
        m.record_win("EURUSD")
        self.assertEqual(m.level_for("EURUSD"), 1)
        self.assertEqual(m.amount_for("EURUSD"), 10)
        self.assertFalse(m.on_cooldown("EURUSD"))

    def test_never_exceeds_max_level(self):
        m = self.make()
        m.ensure_tracked("EURUSD")
        m.record_loss("EURUSD", 9, False)
        m.clear_cooldown("EURUSD")  # bypass the cap to test max level
        m.consecutive_losses["EURUSD"] = 0
        update = m.record_loss("EURUSD", 9, False)
        self.assertEqual(update["action"], "at_max")
        self.assertEqual(m.level_for("EURUSD"), 2)


class TestSessionLimits(unittest.TestCase):

    def test_floor_and_target(self):
        limits = SessionLimits(1000, stop_loss_pct=0.70, profit_target_pct=1.20)
        self.assertEqual(limits.stop_loss_floor, 700.0)
        self.assertEqual(limits.profit_target, 1200.0)
        self.assertIsNone(limits.check(1000))
        self.assertEqual(limits.check(700), "stop_loss")
        self.assertEqual(limits.check(1200), "profit_target")


class TestTimeFilter(unittest.TestCase):

    def test_noisy_windows(self):
        def at(minute, second=0):
            return datetime(2026, 1, 1, 12, minute, second)

        self.assertGreater(noisy_window_wait(at(57)), 0)   # before the hour
        self.assertGreater(noisy_window_wait(at(3)), 0)    # after the hour
        self.assertGreater(noisy_window_wait(at(30)), 0)   # half hour
        self.assertEqual(noisy_window_wait(at(15)), 0)     # clean
        self.assertEqual(noisy_window_wait(at(45)), 0)     # clean


if __name__ == "__main__":
    unittest.main()
