"""
FastAPI dashboard server: REST + WebSocket over the trading engine and store.

    python -m iqoption_startup.presentation.web.server        (or CLI option 3)

Endpoints:
    GET  /api/status              engine + session snapshot
    POST /api/session/start      {market_type, amount, demo, ...}
    POST /api/session/stop
    GET  /api/sessions           past sessions
    GET  /api/sessions/{id}      one session + trades + balance curve
    GET  /api/trades             recent trades across sessions
    GET  /api/analytics          win rate / P/L aggregates
    GET  /api/chart/{asset}      candles + indicators + trade markers
    WS   /ws                     live event stream
"""
import asyncio
import json
import logging
import math
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ...config import StrategyConfig
from ...domain.indicators import calculate_bollinger_bands
from ...infrastructure.demo import DemoBroker
from ...infrastructure.iqoption.broker import IQOptionBroker
from ...infrastructure.store import Store
from ...runner import build_engine
from ...application import strategy_port

logger = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).parent / "static"


def json_safe(value):
    """Replace non-finite floats (NaN from warm-up indicator windows) with None."""
    if isinstance(value, dict):
        return {k: json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    return value


class SessionRequest(BaseModel):
    market_type: str = "otc"
    amount: Optional[float] = None
    max_trades: Optional[int] = None
    min_payout: Optional[float] = None
    balance_type: Optional[str] = None
    demo: bool = False
    speed: Optional[float] = None          # demo acceleration
    time_filter_enabled: Optional[bool] = None
    strategy: Optional[str] = None         # registered strategy name
    strategy_params: Optional[dict] = None  # that strategy's overrides


class Broadcaster:
    """Fans engine events (from the engine thread) out to WebSocket clients."""

    def __init__(self):
        self.clients = set()
        self.loop = None

    def attach_loop(self, loop):
        self.loop = loop

    def handle_event(self, event):
        if self.loop is None:
            return
        message = json.dumps(json_safe(event.to_dict()), default=str)
        self.loop.call_soon_threadsafe(self._broadcast, message)

    def _broadcast(self, message):
        for ws in list(self.clients):
            asyncio.ensure_future(self._send(ws, message))

    async def _send(self, ws, message):
        try:
            await ws.send_text(message)
        except Exception:
            self.clients.discard(ws)


store = Store()
broadcaster = Broadcaster()
engine = None  # created per session in start_session


@asynccontextmanager
async def lifespan(app):
    broadcaster.attach_loop(asyncio.get_running_loop())
    yield
    if engine and engine.running:
        engine.stop()


app = FastAPI(title="IQ Option Trading Dashboard", lifespan=lifespan)


@app.get("/api/status")
def get_status():
    if engine is None:
        return {"state": "idle"}
    return json_safe(engine.status())


@app.get("/api/strategies")
def list_strategies():
    """Everything the navigator needs to render: one entry per strategy
    discovered in strategies/, with its tunables and their defaults."""
    out = []
    for name, strat in sorted(strategy_port.available().items()):
        out.append({
            "name": name,
            "description": strat.description,
            "timeframes": strat.timeframes(),
            "params": [{"name": p.name, "default": p.default, "kind": p.kind,
                        "choices": list(p.choices), "label": p.label or p.name,
                        "help": p.help}
                       for p in strat.params()],
        })
    return {"strategies": out, "default": "bollinger_bands"}


@app.post("/api/session/start")
def start_session(req: SessionRequest):
    global engine
    if engine and engine.running:
        raise HTTPException(409, "A session is already running")

    if req.strategy and strategy_port.get(req.strategy) is None:
        known = ", ".join(sorted(strategy_port.available()))
        raise HTTPException(400, f"Unknown strategy {req.strategy!r}. Available: {known}")

    overrides = {k: v for k, v in {
        "amount": req.amount, "max_trades": req.max_trades,
        "min_payout": req.min_payout, "balance_type": req.balance_type,
        "time_filter_enabled": req.time_filter_enabled,
        "strategy": req.strategy, "strategy_params": req.strategy_params,
    }.items() if v is not None}
    config = StrategyConfig.from_env(market_type=req.market_type, **overrides)
    config.demo = req.demo
    # A guard used to reject every non-digital market on a REAL balance here.
    # It rested on a wrong inference -- see the note in
    # strategies/bollinger_bands.run_strategy. Orders were timing out inside
    # the client on deactivated endpoints, not being refused by the broker.
    if req.demo:
        config.speed = req.speed or 60.0    # demo defaults to 60x
        config.time_filter_enabled = False if req.time_filter_enabled is None else config.time_filter_enabled
        config.round_wait_seconds = 10
        config.balance_type = "PRACTICE"    # simulator money, never label it REAL

    engine, _ = build_engine(config, store=store)
    engine.bus.subscribe(broadcaster.handle_event)
    session_id = engine.start(config)
    return {"session_id": session_id, "config": config.to_dict()}


@app.post("/api/session/stop")
def stop_session():
    if engine is None or not engine.running:
        raise HTTPException(409, "No session is running")
    engine.stop()
    return {"stopping": True}


@app.get("/api/sessions")
def list_sessions(limit: int = 50):
    return [_with_strategy(s) for s in store.sessions(limit)]


def _strategy_of(session):
    """Strategy name out of a session's stored config.

    Sessions recorded before strategies became pluggable have no such key,
    so they report an em dash rather than being dropped from a filter.
    """
    try:
        return json.loads(session.get("config_json") or "{}").get("strategy") or "—"
    except (ValueError, TypeError):
        return "—"


def _with_strategy(session):
    out = dict(session)
    out["strategy"] = _strategy_of(session)
    return out


@app.get("/api/sessions/{session_id}")
def get_session(session_id: str):
    session = store.session(session_id)
    if not session:
        raise HTTPException(404, "Session not found")
    return {
        "session": session,
        "trades": store.trades(session_id),
        "balance_history": store.balance_history(session_id),
        "events": store.recent_events(session_id),
    }


@app.get("/api/trades")
def list_trades(limit: int = 200):
    """Trades carry only a session_id, so resolve each one's strategy from
    its session. One lookup table, not a query per row."""
    trades = store.trades(limit=limit)
    by_session = {s["id"]: _strategy_of(s) for s in store.sessions(500)}
    return [dict(t, strategy=by_session.get(t.get("session_id"), "—"))
            for t in trades]


@app.get("/api/analytics")
def analytics(include_demo: bool = True):
    return store.analytics(include_demo=include_demo)


@app.get("/api/failures")
def trade_failures():
    """Why recent trade placements were rejected, grouped by reason and asset."""
    from ...infrastructure.iqoption.helpers import get_trade_failure_stats
    return json_safe(get_trade_failure_stats())


@app.get("/api/chart/{asset}")
def chart(asset: str, timeframe: int = 120, count: int = 60):
    """Candles + Bollinger Bands for one asset, plus this asset's trade markers."""
    broker = _market_data_source()
    if broker is None:
        raise HTTPException(
            503, "No market data source: start a session first (or a demo session)")
    try:
        candles = broker.candles(asset, timeframe, count)
    except Exception as e:
        raise HTTPException(502, f"Could not fetch candles: {e}")
    if not candles:
        raise HTTPException(404, f"No candle data for {asset}")

    df = calculate_bollinger_bands(candles)
    df = df.replace({float("nan"): None})
    out = []
    for _, row in df.iterrows():
        out.append({
            "time": int(row["timestamp"]) if row.get("timestamp") is not None else None,
            "open": row.get("open"), "high": row.get("high"),
            "low": row.get("low"), "close": row.get("close"),
            "upper": row.get("upper_band"), "middle": row.get("middle_band"),
            "lower": row.get("lower_band"),
        })
    markers = [
        {"time": t["opened_at"], "direction": t["direction"],
         "result": t["result"], "amount": t["amount"]}
        for t in store.trades(limit=500) if t["asset"] == asset
    ]
    return {"asset": asset, "candles": out, "markers": markers}


def _market_data_source():
    """The running engine's live broker if alive; else a fresh demo broker."""
    if engine and engine.running and engine.broker:
        return engine.broker
    return IQOptionBroker(DemoBroker(speed=1.0))


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    broadcaster.clients.add(ws)
    try:
        await ws.send_text(json.dumps(
            {"type": "hello", "payload": get_status()}, default=str))
        while True:
            await ws.receive_text()  # keepalive pings from the client
    except WebSocketDisconnect:
        pass
    finally:
        broadcaster.clients.discard(ws)


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


def serve(host="127.0.0.1", port=8000):
    import uvicorn
    print(f"\nDashboard: http://{host}:{port}\n")
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    serve()
