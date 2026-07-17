"""
The trading engine: the old 670-line run_strategy loop as a stoppable,
observable state machine.

The engine runs a session in a background thread, publishes every step to the
EventBus, and exposes a thread-safe status snapshot. It talks to any object
with the IQ Option API surface (the real client or the demo broker).
"""
import logging
import threading
import time
import uuid
from datetime import datetime

from ..config import StrategyConfig
from ..indicators.bollinger import calculate_bollinger_bands, higher_timeframe_trend
from ..indicators.signals import analyze_signals
from ..execution.assets import discover_assets, rank_assets_by_payout
from ..execution.trader import place_multiple_trades, check_multiple_trade_results
from ..risk import AdaptiveMode, MartingaleManager, SessionLimits, noisy_window_wait
from ..utils.helpers import get_balance, get_candles, check_payout
from .events import Event, EventBus, EventType

logger = logging.getLogger(__name__)

# Market type -> trade style used by the execution layer
_MARKET_STYLE = {"otc": "binary", "blitz": "blitz", "digital": "digital", "forex": "binary"}


class TradingEngine:
    """
    Owns one trading session at a time.

    Args:
        api_factory: callable() -> connected API instance (or None on failure).
                     Called again on reconnects.
        bus: EventBus to publish to (a new one is created if omitted)
    """

    def __init__(self, api_factory, bus=None):
        self.api_factory = api_factory
        self.bus = bus or EventBus()
        self._thread = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._status = {"state": "idle"}
        self.session_id = None
        self.config = None
        self.api = None  # live API client while a session runs

    # ---- Public control ---------------------------------------------------

    def start(self, config: StrategyConfig):
        with self._lock:
            if self._thread and self._thread.is_alive():
                raise RuntimeError("A session is already running")
            self.session_id = uuid.uuid4().hex[:12]
            self.config = config
            self._stop.clear()
            self._status = {"state": "connecting", "session_id": self.session_id}
            self._thread = threading.Thread(
                target=self._run, name=f"engine-{self.session_id}", daemon=True)
            self._thread.start()
        return self.session_id

    def stop(self):
        self._stop.set()

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def status(self):
        with self._lock:
            return dict(self._status)

    # ---- Internals --------------------------------------------------------

    def _emit(self, event_type, **payload):
        self.bus.publish(Event(event_type, self.session_id, payload))

    def _say(self, message, **extra):
        """Progress line for humans (console subscriber prints it, UI shows it)."""
        self._emit(EventType.STATUS, message=message, **extra)

    def _update_status(self, **kv):
        with self._lock:
            self._status.update(kv)

    def _sleep(self, seconds, reason=None):
        """Stop-aware, speed-scaled sleep. Returns False if stopped early."""
        deadline = time.time() + self.config.wait(seconds)
        while time.time() < deadline:
            if self._stop.is_set():
                return False
            time.sleep(min(0.5, max(0.0, deadline - time.time())))
        return not self._stop.is_set()

    def _connect(self):
        api = self.api_factory()
        if not api:
            self._emit(EventType.ERROR, message="Failed to connect to IQ Option")
        self.api = api
        return api

    def _run(self):
        cfg = self.config
        reason = "completed"
        session = _SessionState(cfg)
        api = None
        try:
            api = self._connect()
            if not api:
                reason = "connect_failed"
                return

            balance = get_balance(api, cfg.balance_type)
            session.balance = balance
            session.starting_balance = balance
            limits = SessionLimits(balance, cfg.stop_loss_pct, cfg.profit_target_pct)

            self._update_status(
                state="running", market_type=cfg.market_type, demo=cfg.demo,
                balance=balance, starting_balance=balance,
                stop_loss_floor=limits.stop_loss_floor, profit_target=limits.profit_target,
                trades_today=0, max_trades=cfg.max_trades,
                wins=0, losses=0, ties=0, total_pl=0.0,
                mode=session.mode.label, assets={},
            )
            self._emit(EventType.SESSION_STARTED,
                       market_type=cfg.market_type, balance_type=cfg.balance_type,
                       demo=cfg.demo, balance=balance, config=cfg.to_dict())
            self._emit(EventType.BALANCE, balance=balance)
            self._say(f"Connected. Balance: {balance:.2f} ({cfg.balance_type})"
                      f" | stop-loss {limits.stop_loss_floor:.2f}"
                      f" | target {limits.profit_target:.2f}")

            # Asset discovery + payout ranking
            self._say(f"Discovering {cfg.market_type} assets...")
            assets = discover_assets(api, cfg.market_type)
            if not assets:
                self._say("No assets are currently open for this market type.")
                reason = "no_assets"
                return
            top_assets = rank_assets_by_payout(
                api, assets, cfg.duration, top_n=10,
                min_payout=cfg.min_payout, market_type=cfg.market_type)
            session.watch(top_assets)
            self._emit(EventType.ASSETS_SELECTED,
                       assets=[{"asset": a, "payout": p} for a, p in top_assets])
            self._say(f"Monitoring {len(top_assets)} assets: "
                      + ", ".join(a for a, _ in top_assets))

            best_asset, best_payout = top_assets[0]
            if best_payout < cfg.min_payout:
                self._say(f"Warning: best payout {best_payout}% on {best_asset} is below "
                          f"the {cfg.min_payout}% minimum — proceeding with caution.")

            # Main round loop
            while session.trades_today < cfg.max_trades and not self._stop.is_set():
                stop_reason = self._round(api, session, limits)
                if stop_reason:
                    reason = stop_reason
                    break
                if session.trades_today < cfg.max_trades:
                    self._say("Round complete. Waiting before next round...")
                    if not self._sleep(cfg.round_wait_seconds):
                        break

            if self._stop.is_set():
                reason = "stopped_by_user"
            elif session.trades_today >= cfg.max_trades and reason == "completed":
                reason = "max_trades_reached"

        except Exception as e:
            logger.exception("Engine crashed")
            self._emit(EventType.ERROR, message=f"Engine error: {e}")
            reason = "error"
        finally:
            final_balance = None
            if api:
                try:
                    final_balance = get_balance(api, cfg.balance_type)
                except Exception:
                    logger.warning("Could not read final balance")
            self._update_status(state="stopped", stop_reason=reason,
                                balance=final_balance)
            self._emit(EventType.SESSION_ENDED,
                       reason=reason, balance=final_balance,
                       wins=session.wins, losses=session.losses, ties=session.ties,
                       total_pl=round(session.total_pl, 2),
                       trades=session.trades_today)
            self._say(f"Session ended ({reason}). "
                      f"{session.wins}W/{session.losses}L/{session.ties}T, "
                      f"P/L {session.total_pl:+.2f}")

    # ---- One trading round ------------------------------------------------

    def _round(self, api, session, limits):
        """Run one analyze→trade→settle round. Returns a stop reason or None."""
        cfg = self.config

        # Connection watchdog
        if not api.check_connect():
            self._say("Connection lost; reconnecting...")
            api = self._connect()
            if not api:
                return "connection_lost"
            session.balance = get_balance(api, cfg.balance_type)

        # Session limits
        stop = limits.check(session.balance)
        if stop == "stop_loss":
            self._say(f"Stop-loss hit: balance {session.balance:.2f} <= {limits.stop_loss_floor:.2f}")
            return "stop_loss"
        if stop == "profit_target":
            self._say(f"Profit target reached: balance {session.balance:.2f} >= {limits.profit_target:.2f}")
            return "profit_target"

        # Time filter: skip noisy minute windows around :00 and :30
        if cfg.time_filter_enabled:
            wait = noisy_window_wait(datetime.now())
            if wait > 0:
                self._say(f"Time filter: waiting {wait}s for a clean window")
                if not self._sleep(wait):
                    return "stopped_by_user"

        # Adaptive mode
        mode = session.mode
        self._update_status(mode=mode.label)
        self._say(f"[Adaptive mode: {mode.label}]")
        if mode.wants_cooldown:
            self._say("Market unfavorable — cooling down 60s before this round")
            if not self._sleep(60):
                return "stopped_by_user"

        # Analyze all monitored assets
        orders = []
        for asset, payout in session.watched:
            if self._stop.is_set():
                return "stopped_by_user"
            if session.trades_today + len(orders) >= cfg.max_trades:
                break
            decision = self._analyze_asset(api, session, asset, payout, mode.threshold)
            if decision:
                orders.append(decision)

        if not orders:
            self._say("No qualifying signals this round")
            self._emit(EventType.ROUND_COMPLETED, trades=0, wins=0, losses=0, pl=0)
            return None

        # Cap to the daily budget
        remaining = cfg.max_trades - session.trades_today
        if len(orders) > remaining:
            self._say(f"Capping to {remaining} trades to stay within the daily limit")
            orders = orders[:remaining]

        return self._execute_round(api, session, orders)

    def _analyze_asset(self, api, session, asset, payout, threshold):
        """Analyze one asset; returns an order dict or None."""
        cfg = self.config
        martingale = session.martingale

        if martingale.on_cooldown(asset):
            self._say(f"{asset}: on cooldown after consecutive losses, skipping round")
            martingale.clear_cooldown(asset)
            return None

        try:
            candles = get_candles(api, asset, cfg.timeframe, cfg.candle_count)
            if not candles or len(candles) < 2:
                self._say(f"{asset}: insufficient candle data, skipping")
                return None
            df = calculate_bollinger_bands(candles, cfg.bb_period, cfg.bb_std_dev)

            htf = "neutral"
            try:
                htf = higher_timeframe_trend(
                    get_candles(api, asset, 300, 20), cfg.bb_period, cfg.bb_std_dev)
            except Exception as e:
                logger.warning(f"No 5m trend for {asset}: {e}")

            result = analyze_signals(df, threshold=threshold, htf_trend=htf)
        except Exception as e:
            logger.error(f"Analysis failed for {asset}: {e}")
            self._emit(EventType.ERROR, message=f"Analysis failed for {asset}: {e}")
            return None

        last = df.iloc[-1]
        streak_dir, streak = session.bump_streak(asset, result.signal)
        confirmed = result.signal != "none" and streak >= cfg.confirmation_streak

        analysis = {
            "asset": asset, "payout": payout, "htf_trend": htf,
            "streak": streak, "confirmed": confirmed,
            "close": float(last["close"]),
            "upper_band": float(last["upper_band"]),
            "middle_band": float(last["middle_band"]),
            "lower_band": float(last["lower_band"]),
            **result.to_dict(),
        }
        self._emit(EventType.ANALYSIS, **analysis)
        session.record_analysis(asset, analysis)
        self._update_status(assets=session.asset_snapshot())

        if result.signal == "none":
            return None
        if not confirmed:
            self._say(f"{asset}: {result.signal.upper()} streak {streak}/"
                      f"{cfg.confirmation_streak}, waiting for confirmation")
            return None

        # Re-check payout right before trading
        current_payout = check_payout(api, asset, cfg.duration)
        if current_payout < cfg.min_payout:
            self._say(f"{asset}: payout dropped to {current_payout}%, skipping")
            return None

        self._emit(EventType.SIGNAL_CONFIRMED, asset=asset,
                   direction=result.signal, strength=result.strength, streak=streak)
        martingale.ensure_tracked(asset)
        return {
            "asset": asset,
            "action": result.signal,
            "amount": martingale.amount_for(asset),
            "payout": current_payout,
            "strength": result.strength,
            "level": martingale.level_for(asset),
        }

    def _execute_round(self, api, session, orders):
        """Place orders, wait for expiry, settle, and update risk state."""
        cfg = self.config
        style = _MARKET_STYLE[cfg.market_type]

        self._say(f"Placing {len(orders)} trade(s): "
                  + ", ".join(f"{o['asset']} {o['action'].upper()} {o['amount']:.2f}"
                              for o in orders))
        order_ids = place_multiple_trades(api, orders, cfg.duration, style)

        placed = []
        seen_ids = set()
        for order, order_id in zip(orders, order_ids):
            if order_id is None:
                continue
            if order_id in seen_ids:
                self._say(f"Warning: duplicate order ID {order_id}; counting once")
                continue
            seen_ids.add(order_id)
            placed.append({**order, "order_id": order_id})
            self._emit(EventType.TRADE_OPENED,
                       order_id=order_id, asset=order["asset"], direction=order["action"],
                       amount=order["amount"], payout=order["payout"],
                       signal_strength=order["strength"], martingale_level=order["level"],
                       duration=cfg.duration, demo=cfg.demo)

        if not placed:
            session.all_failed_rounds += 1
            self._say("Failed to place any trades this round")
            if session.all_failed_rounds >= 2:
                self._say("All trades failed for 2 consecutive rounds — the selected "
                          "market type is likely unavailable on this account. Stopping.")
                return "orders_rejected"
            return None
        session.all_failed_rounds = 0
        session.trades_today += len(placed)
        self._update_status(trades_today=session.trades_today)

        # Wait out the expiry (connection-checked, stop-aware)
        expiry = cfg.duration * 60
        self._say(f"Waiting {cfg.duration} minute(s) for trades to expire...")
        waited = 0
        while waited < expiry:
            if not self._sleep(min(30, expiry - waited)):
                return "stopped_by_user"
            waited += 30
            if waited % 60 == 0 and not api.check_connect():
                self._say("Connection dropped mid-trade; reconnecting...")
                api = self._connect()
                if not api:
                    return "connection_lost"
        self._sleep(5)

        # Settle
        if not api.check_connect():
            api = self._connect()
            if not api:
                self._emit(EventType.ERROR, message="Cannot check results: reconnect failed",
                           order_ids=[p["order_id"] for p in placed])
                return "connection_lost"
        results = check_multiple_trade_results(api, [p["order_id"] for p in placed])

        round_wins = round_losses = 0
        round_pl = 0.0
        for trade, (result, profit) in zip(placed, results):
            asset = trade["asset"]
            self._emit(EventType.TRADE_RESULT,
                       order_id=trade["order_id"], asset=asset, direction=trade["action"],
                       amount=trade["amount"], result=result, profit=profit, demo=cfg.demo)
            session.tally(result, profit)
            if result == "win":
                round_wins += 1
                round_pl += profit
                update = session.martingale.record_win(asset)
                self._emit(EventType.MARTINGALE, asset=asset, **update)
            elif result == "lose":
                round_losses += 1
                round_pl += profit
                update = session.martingale.record_loss(
                    asset, trade["strength"], session.mode.martingale_paused)
                self._emit(EventType.MARTINGALE, asset=asset, **update)
            elif result == "tie":
                round_pl += profit

        # Adaptive mode bookkeeping
        old_label = session.mode.label
        streak_ended = session.mode.record_round(round_wins, round_losses)
        if session.mode.label != old_label:
            self._emit(EventType.MODE_CHANGED, mode=session.mode.label,
                       consecutive_loss_rounds=session.mode.consecutive_loss_rounds)
            if streak_ended:
                self._say(f"Streak broken after {streak_ended} loss rounds — back to Normal")
            else:
                self._say(f"Mode change: {session.mode.label}")

        # Refresh balance
        try:
            session.balance = get_balance(api, cfg.balance_type)
            self._emit(EventType.BALANCE, balance=session.balance)
        except Exception as e:
            logger.error(f"Balance refresh failed: {e}")

        self._emit(EventType.ROUND_COMPLETED,
                   trades=len(placed), wins=round_wins, losses=round_losses,
                   pl=round(round_pl, 2))
        win_rate = session.win_rate
        self._update_status(
            wins=session.wins, losses=session.losses, ties=session.ties,
            total_pl=round(session.total_pl, 2), win_rate=round(win_rate, 1),
            balance=session.balance, mode=session.mode.label,
            martingale=session.martingale.snapshot())
        self._say(f"Session: {session.wins}W/{session.losses}L/{session.ties}T"
                  f" | win rate {win_rate:.1f}% | P/L {session.total_pl:+.2f}"
                  f" | balance {session.balance:.2f}")
        return None


class _SessionState:
    """Mutable state for one session, grouped so the engine stays readable."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.balance = 0.0
        self.starting_balance = 0.0
        self.trades_today = 0
        self.wins = self.losses = self.ties = self.errors = 0
        self.total_pl = 0.0
        self.all_failed_rounds = 0
        self.mode = AdaptiveMode()
        self.martingale = MartingaleManager(
            base_amount=cfg.amount,
            factor=cfg.martingale_factor,
            max_level=cfg.max_martingale_level)
        self.watched = []            # [(asset, payout), ...]
        self._streaks = {}           # asset -> (direction, count)
        self._analyses = {}          # asset -> last analysis dict

    def watch(self, top_assets):
        self.watched = list(top_assets)

    def bump_streak(self, asset, signal):
        if signal == "none":
            self._streaks[asset] = ("none", 0)
            return "none", 0
        prev_dir, prev_count = self._streaks.get(asset, ("none", 0))
        count = prev_count + 1 if prev_dir == signal else 1
        self._streaks[asset] = (signal, count)
        return signal, count

    def record_analysis(self, asset, analysis):
        self._analyses[asset] = analysis

    def asset_snapshot(self):
        return dict(self._analyses)

    def tally(self, result, profit):
        if result == "win":
            self.wins += 1
        elif result == "lose":
            self.losses += 1
        elif result == "tie":
            self.ties += 1
        else:
            self.errors += 1
            return
        self.total_pl += profit

    @property
    def win_rate(self):
        decided = self.wins + self.losses + self.ties
        return (self.wins / decided * 100) if decided else 0.0
