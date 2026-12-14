"""
Tests for the event bus, SQLite store, and an end-to-end demo engine session.
"""
import os
import tempfile
import time
import unittest

from iqoption_startup.config import StrategyConfig
from iqoption_startup.infrastructure.demo import DemoBroker
from iqoption_startup.domain.events import Event, EventBus, EventType
from iqoption_startup.infrastructure.store import Store


class TestEventBus(unittest.TestCase):

    def test_publish_reaches_subscribers(self):
        bus = EventBus()
        seen = []
        bus.subscribe(seen.append)
        bus.publish(Event(EventType.STATUS, "s1", {"message": "hi"}))
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].payload["message"], "hi")

    def test_subscriber_exception_does_not_break_others(self):
        bus = EventBus()
        seen = []
        bus.subscribe(lambda e: 1 / 0)
        bus.subscribe(seen.append)
        bus.publish(Event(EventType.STATUS, "s1", {}))
        self.assertEqual(len(seen), 1)

    def test_unsubscribe(self):
        bus = EventBus()
        seen = []
        cb = bus.subscribe(seen.append)
        bus.unsubscribe(cb)
        bus.publish(Event(EventType.STATUS, "s1", {}))
        self.assertEqual(seen, [])


class TestStore(unittest.TestCase):

    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.store = Store(self.db_path)

    def tearDown(self):
        for suffix in ("", "-wal", "-shm"):
            try:
                os.unlink(self.db_path + suffix)
            except FileNotFoundError:
                pass

    def test_session_lifecycle_and_trades(self):
        sid = "test-session"
        self.store.handle_event(Event(EventType.SESSION_STARTED, sid, {
            "market_type": "otc", "balance_type": "PRACTICE",
            "demo": True, "balance": 1000, "config": {}}))
        self.store.handle_event(Event(EventType.TRADE_OPENED, sid, {
            "order_id": 1, "asset": "EURUSD-OTC", "direction": "call",
            "amount": 5, "payout": 85, "signal_strength": 7,
            "martingale_level": 1, "demo": True}))
        self.store.handle_event(Event(EventType.TRADE_RESULT, sid, {
            "order_id": 1, "result": "win", "profit": 4.25}))
        self.store.handle_event(Event(EventType.BALANCE, sid, {"balance": 1004.25}))
        self.store.handle_event(Event(EventType.SESSION_ENDED, sid, {
            "balance": 1004.25, "wins": 1, "losses": 0, "ties": 0,
            "total_pl": 4.25, "reason": "max_trades_reached"}))

        session = self.store.session(sid)
        self.assertEqual(session["stop_reason"], "max_trades_reached")
        self.assertEqual(session["wins"], 1)

        trades = self.store.trades(sid)
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0]["result"], "win")
        self.assertAlmostEqual(trades[0]["profit"], 4.25)

        self.assertEqual(len(self.store.balance_history(sid)), 1)

        totals = self.store.analytics()["totals"]
        self.assertEqual(totals["trades"], 1)
        self.assertEqual(totals["wins"], 1)

    def test_bad_event_does_not_raise(self):
        self.store.handle_event(Event(EventType.TRADE_RESULT, "x", {"order_id": None}))


class TestDemoBroker(unittest.TestCase):

    def test_candles_have_expected_shape(self):
        broker = DemoBroker(seed=1)
        candles = broker.get_candles("EURUSD-OTC", 120, 20)
        self.assertEqual(len(candles), 20)
        for key in ("from", "open", "close", "max", "min", "volume"):
            self.assertIn(key, candles[0])

    def test_buy_and_settle(self):
        broker = DemoBroker(balance=100, speed=1000, seed=1)
        success, order_id = broker.buy(10, "EURUSD-OTC", "call", 1)
        self.assertTrue(success)
        self.assertEqual(broker.get_balance(), 90)
        time.sleep(0.1)  # 100s of sim time at speed 1000
        self.assertIsNotNone(broker.get_async_order(order_id))
        profit = broker.check_win_v3(order_id)
        if profit > 0:
            self.assertAlmostEqual(broker.get_balance(), 90 + 10 + profit, places=2)
        elif profit == 0:
            self.assertAlmostEqual(broker.get_balance(), 100, places=2)
        else:
            self.assertAlmostEqual(broker.get_balance(), 90, places=2)

    def test_insufficient_balance_rejected(self):
        broker = DemoBroker(balance=5, seed=1)
        success, msg = broker.buy(10, "EURUSD-OTC", "call", 1)
        self.assertFalse(success)
        self.assertIn("not enough money", msg)


class TestEngineDemoSession(unittest.TestCase):
    """End-to-end: a heavily accelerated demo session through the real engine."""

    def test_full_session(self):
        from iqoption_startup.strategies.bollinger_bands import build_engine

        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            store = Store(db_path)
            cfg = StrategyConfig(
                demo=True, speed=200, max_trades=2, amount=5,
                time_filter_enabled=False, round_wait_seconds=5)
            engine, _ = build_engine(cfg, store=store)
            events = []
            engine.bus.subscribe(lambda e: events.append(e.type))

            sid = engine.start(cfg)
            deadline = time.time() + 90
            while engine.running and time.time() < deadline:
                time.sleep(0.5)
            engine.stop()
            time.sleep(1)

            types = set(events)
            self.assertIn(EventType.SESSION_STARTED, types)
            self.assertIn(EventType.SESSION_ENDED, types)
            self.assertIn(EventType.ANALYSIS, types)

            status = engine.status()
            self.assertEqual(status["state"], "stopped")
            self.assertIsNotNone(self.assertSessionPersisted(store, sid))
        finally:
            for suffix in ("", "-wal", "-shm"):
                try:
                    os.unlink(db_path + suffix)
                except FileNotFoundError:
                    pass

    def assertSessionPersisted(self, store, sid):
        session = store.session(sid)
        self.assertIsNotNone(session)
        return session


if __name__ == "__main__":
    unittest.main()
