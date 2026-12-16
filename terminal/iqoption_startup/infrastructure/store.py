"""
SQLite persistence for sessions, trades, events, and balance history.

The Store subscribes to the EventBus and writes everything down; the dashboard
reads it back for history and analytics. sqlite3 with WAL so the engine thread
and web server can read/write concurrently.
"""
import json
import logging
import sqlite3
import threading
from pathlib import Path

from ..domain.events import EventType

logger = logging.getLogger(__name__)

DEFAULT_DB_PATH = Path(__file__).resolve().parents[2] / "data" / "trading.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    started_at REAL NOT NULL,
    ended_at REAL,
    market_type TEXT,
    balance_type TEXT,
    demo INTEGER DEFAULT 0,
    starting_balance REAL,
    final_balance REAL,
    wins INTEGER DEFAULT 0,
    losses INTEGER DEFAULT 0,
    ties INTEGER DEFAULT 0,
    total_pl REAL DEFAULT 0,
    stop_reason TEXT,
    config_json TEXT
);
CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    order_id TEXT,
    asset TEXT NOT NULL,
    direction TEXT NOT NULL,
    amount REAL NOT NULL,
    payout REAL,
    signal_strength INTEGER,
    martingale_level INTEGER,
    opened_at REAL NOT NULL,
    settled_at REAL,
    result TEXT,
    profit REAL,
    demo INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    ts REAL NOT NULL,
    type TEXT NOT NULL,
    payload_json TEXT
);
CREATE TABLE IF NOT EXISTS balance_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    ts REAL NOT NULL,
    balance REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_trades_session ON trades(session_id);
CREATE INDEX IF NOT EXISTS idx_events_session ON events(session_id);
CREATE INDEX IF NOT EXISTS idx_balance_session ON balance_history(session_id);
"""

# Event types worth keeping in the events table (ANALYSIS is high-volume noise)
_PERSISTED_EVENTS = {
    EventType.SESSION_STARTED, EventType.SESSION_ENDED, EventType.STATUS,
    EventType.ASSETS_SELECTED, EventType.SIGNAL_CONFIRMED, EventType.TRADE_OPENED,
    EventType.TRADE_RESULT, EventType.ROUND_COMPLETED, EventType.MODE_CHANGED,
    EventType.MARTINGALE, EventType.ERROR,
}


class Store:
    def __init__(self, db_path=None):
        self.db_path = Path(db_path) if db_path else DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        with self._conn() as conn:
            conn.executescript(_SCHEMA)

    def _conn(self):
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.db_path, timeout=10)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            self._local.conn = conn
        return conn

    # ---- Event subscriber -------------------------------------------------

    def handle_event(self, event):
        """EventBus subscriber: fan events out into the relational tables."""
        try:
            self._handle(event)
        except Exception:
            logger.exception("Store failed to persist event %s", event.type)

    def _handle(self, e):
        conn = self._conn()
        p = e.payload
        with conn:
            if e.type in _PERSISTED_EVENTS:
                conn.execute(
                    "INSERT INTO events (session_id, ts, type, payload_json) VALUES (?,?,?,?)",
                    (e.session_id, e.ts, e.type, json.dumps(p, default=str)),
                )
            if e.type == EventType.SESSION_STARTED:
                conn.execute(
                    """INSERT OR REPLACE INTO sessions
                       (id, started_at, market_type, balance_type, demo, starting_balance, config_json)
                       VALUES (?,?,?,?,?,?,?)""",
                    (e.session_id, e.ts, p.get("market_type"), p.get("balance_type"),
                     1 if p.get("demo") else 0, p.get("balance"), json.dumps(p.get("config", {}))),
                )
            elif e.type == EventType.SESSION_ENDED:
                conn.execute(
                    """UPDATE sessions SET ended_at=?, final_balance=?, wins=?, losses=?,
                       ties=?, total_pl=?, stop_reason=? WHERE id=?""",
                    (e.ts, p.get("balance"), p.get("wins", 0), p.get("losses", 0),
                     p.get("ties", 0), p.get("total_pl", 0), p.get("reason"), e.session_id),
                )
            elif e.type == EventType.TRADE_OPENED:
                conn.execute(
                    """INSERT INTO trades
                       (session_id, order_id, asset, direction, amount, payout,
                        signal_strength, martingale_level, opened_at, demo)
                       VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (e.session_id, str(p.get("order_id")), p.get("asset"), p.get("direction"),
                     p.get("amount"), p.get("payout"), p.get("signal_strength"),
                     p.get("martingale_level"), e.ts, 1 if p.get("demo") else 0),
                )
            elif e.type == EventType.TRADE_RESULT:
                conn.execute(
                    """UPDATE trades SET settled_at=?, result=?, profit=?
                       WHERE session_id=? AND order_id=? AND result IS NULL""",
                    (e.ts, p.get("result"), p.get("profit"),
                     e.session_id, str(p.get("order_id"))),
                )
            elif e.type == EventType.BALANCE:
                conn.execute(
                    "INSERT INTO balance_history (session_id, ts, balance) VALUES (?,?,?)",
                    (e.session_id, e.ts, p.get("balance")),
                )

    # ---- Queries for the dashboard ---------------------------------------

    def _rows(self, query, params=()):
        return [dict(r) for r in self._conn().execute(query, params).fetchall()]

    def sessions(self, limit=50):
        return self._rows(
            "SELECT * FROM sessions ORDER BY started_at DESC LIMIT ?", (limit,))

    def session(self, session_id):
        rows = self._rows("SELECT * FROM sessions WHERE id=?", (session_id,))
        return rows[0] if rows else None

    def trades(self, session_id=None, limit=200):
        if session_id:
            return self._rows(
                "SELECT * FROM trades WHERE session_id=? ORDER BY opened_at DESC LIMIT ?",
                (session_id, limit))
        return self._rows("SELECT * FROM trades ORDER BY opened_at DESC LIMIT ?", (limit,))

    def recent_events(self, session_id, limit=100):
        return self._rows(
            "SELECT * FROM events WHERE session_id=? ORDER BY ts DESC LIMIT ?",
            (session_id, limit))

    def balance_history(self, session_id):
        return self._rows(
            "SELECT ts, balance FROM balance_history WHERE session_id=? ORDER BY ts",
            (session_id,))

    def analytics(self, include_demo=True):
        """Aggregate stats across all settled trades."""
        where = "WHERE result IS NOT NULL" + ("" if include_demo else " AND demo=0")
        totals = self._rows(f"""
            SELECT COUNT(*) AS trades,
                   SUM(CASE WHEN result='win' THEN 1 ELSE 0 END) AS wins,
                   SUM(CASE WHEN result='lose' THEN 1 ELSE 0 END) AS losses,
                   SUM(CASE WHEN result='tie' THEN 1 ELSE 0 END) AS ties,
                   COALESCE(SUM(profit), 0) AS total_pl
            FROM trades {where}""")[0]
        by_asset = self._rows(f"""
            SELECT asset, COUNT(*) AS trades,
                   SUM(CASE WHEN result='win' THEN 1 ELSE 0 END) AS wins,
                   COALESCE(SUM(profit), 0) AS pl
            FROM trades {where} GROUP BY asset ORDER BY pl DESC""")
        by_hour = self._rows(f"""
            SELECT CAST(strftime('%H', opened_at, 'unixepoch', 'localtime') AS INTEGER) AS hour,
                   COUNT(*) AS trades,
                   SUM(CASE WHEN result='win' THEN 1 ELSE 0 END) AS wins,
                   COALESCE(SUM(profit), 0) AS pl
            FROM trades {where} GROUP BY hour ORDER BY hour""")
        by_strength = self._rows(f"""
            SELECT signal_strength AS strength, COUNT(*) AS trades,
                   SUM(CASE WHEN result='win' THEN 1 ELSE 0 END) AS wins,
                   COALESCE(SUM(profit), 0) AS pl
            FROM trades {where} AND signal_strength IS NOT NULL
            GROUP BY signal_strength ORDER BY signal_strength""")
        cumulative = self._rows(f"""
            SELECT settled_at AS ts, profit FROM trades {where} ORDER BY settled_at""")
        running = 0.0
        for row in cumulative:
            running += row["profit"] or 0
            row["cumulative_pl"] = round(running, 2)
        return {
            "totals": totals,
            "by_asset": by_asset,
            "by_hour": by_hour,
            "by_strength": by_strength,
            "cumulative": cumulative,
        }
