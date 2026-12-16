"""
Typed events and a thread-safe pub/sub bus.

The engine publishes everything that happens in a session; subscribers render
it (console), persist it (Store), or stream it (dashboard WebSocket).
"""
import logging
import threading
import time
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


class EventType:
    SESSION_STARTED = "session_started"
    SESSION_ENDED = "session_ended"
    STATUS = "status"                    # human-readable progress line
    ASSETS_SELECTED = "assets_selected"
    ANALYSIS = "analysis"                # per-asset signal breakdown each round
    SIGNAL_CONFIRMED = "signal_confirmed"
    TRADE_OPENED = "trade_opened"
    TRADE_RESULT = "trade_result"
    ROUND_COMPLETED = "round_completed"
    BALANCE = "balance"
    MODE_CHANGED = "mode_changed"
    MARTINGALE = "martingale"
    ERROR = "error"


@dataclass
class Event:
    type: str
    session_id: str
    payload: dict = field(default_factory=dict)
    ts: float = field(default_factory=time.time)

    def to_dict(self):
        return {
            "type": self.type,
            "session_id": self.session_id,
            "ts": self.ts,
            "payload": self.payload,
        }


class EventBus:
    """Minimal thread-safe pub/sub. Subscriber exceptions never break the engine."""

    def __init__(self):
        self._subscribers = []
        self._lock = threading.Lock()

    def subscribe(self, callback):
        with self._lock:
            self._subscribers.append(callback)
        return callback

    def unsubscribe(self, callback):
        with self._lock:
            if callback in self._subscribers:
                self._subscribers.remove(callback)

    def publish(self, event):
        with self._lock:
            subscribers = list(self._subscribers)
        for callback in subscribers:
            try:
                callback(event)
            except Exception:
                logger.exception("Event subscriber raised")
