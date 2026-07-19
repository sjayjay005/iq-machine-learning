"""
Backtesting: replay historical candles through the production signal scoring.

Two stages, both pure:

  scan()      walk the candle history exactly like the live engine does —
              20-candle window, adaptive Bollinger Bands, higher-timeframe
              trend — and record call/put strengths at every step.
  evaluate()  turn a scan into trades under a given configuration
              (threshold, confirmation streak, payout, martingale) and
              aggregate the outcomes.

Scanning is the slow part; it's done once. Scenario sweeps re-use the scan.
"""
import logging
from dataclasses import dataclass
from datetime import datetime

from .indicators import calculate_bollinger_bands, higher_timeframe_trend
from .risk import MartingaleManager
from .signals import analyze_signals

logger = logging.getLogger(__name__)

WINDOW = 20  # candles per analysis window, matching the live engine


@dataclass
class ScanPoint:
    """Signal strengths at one candle close, plus the outcome-determining prices."""
    asset: str
    ts: int              # signal candle close timestamp
    hour: int            # local hour of day
    call: int
    put: int
    entry: float         # next candle's open ≈ live entry price
    expiry_close: float  # next candle's close ≈ price at 2-minute expiry


def scan(asset, candles_2m, candles_5m, bb_period=14, bb_std_dev=2):
    """Score every candle of a 2-minute history. Returns a list of ScanPoints."""
    points = []
    fives = sorted(candles_5m, key=lambda c: c["from"])
    five_ts = [c["from"] for c in fives]
    hi = 0

    for i in range(WINDOW - 1, len(candles_2m) - 1):
        window = candles_2m[i - WINDOW + 1:i + 1]
        signal_candle = candles_2m[i]
        next_candle = candles_2m[i + 1]

        # Advance the 5-minute pointer to candles closed at/before this moment
        while hi < len(five_ts) and five_ts[hi] <= signal_candle["from"]:
            hi += 1
        htf_slice = fives[max(0, hi - WINDOW):hi]
        htf = higher_timeframe_trend(htf_slice, bb_period, bb_std_dev)

        try:
            df = calculate_bollinger_bands(window, bb_period, bb_std_dev)
            res = analyze_signals(df, threshold=1, htf_trend=htf)
        except Exception as e:
            logger.debug(f"scan skip at {signal_candle['from']}: {e}")
            continue

        points.append(ScanPoint(
            asset=asset,
            ts=signal_candle["from"],
            hour=datetime.fromtimestamp(signal_candle["from"]).hour,
            call=res.call_strength,
            put=res.put_strength,
            entry=next_candle["open"],
            expiry_close=next_candle["close"],
        ))
    return points


def _signal_at(point, threshold):
    """Reproduce the live signal rule from recorded strengths."""
    if point.call >= threshold and point.call > point.put:
        return "call", point.call
    if point.put >= threshold and point.put > point.call:
        return "put", point.put
    return None, 0


def evaluate(points_by_asset, threshold=6, confirm=2, payout=0.86, stake=1.0,
             martingale=False, martingale_factor=2.5, max_martingale_level=2):
    """
    Turn scans into simulated trades and aggregate results.

    Mirrors the live engine: per-asset consecutive-signal confirmation before
    entry, optional martingale sizing with the same strength gating and
    two-loss cooldown.
    """
    trades = []

    for asset, points in points_by_asset.items():
        streak_dir, streak_len = None, 0
        manager = MartingaleManager(
            base_amount=stake, factor=martingale_factor,
            max_level=max_martingale_level) if martingale else None

        for p in sorted(points, key=lambda x: x.ts):
            direction, strength = _signal_at(p, threshold)
            if direction is None:
                streak_dir, streak_len = None, 0
                continue
            streak_len = streak_len + 1 if streak_dir == direction else 1
            streak_dir = direction
            if streak_len < confirm:
                continue

            if manager:
                if manager.on_cooldown(asset):
                    manager.clear_cooldown(asset)
                    continue
                manager.ensure_tracked(asset)
                amount = manager.amount_for(asset)
                level = manager.level_for(asset)
            else:
                amount, level = stake, 1

            if direction == "call":
                won = p.expiry_close > p.entry
                tie = p.expiry_close == p.entry
            else:
                won = p.expiry_close < p.entry
                tie = p.expiry_close == p.entry

            if tie:
                profit, result = 0.0, "tie"
            elif won:
                profit, result = amount * payout, "win"
            else:
                profit, result = -amount, "lose"

            if manager:
                if result == "win":
                    manager.record_win(asset)
                elif result == "lose":
                    manager.record_loss(asset, strength, defense_mode_paused=False)

            trades.append({
                "asset": asset, "ts": p.ts, "hour": p.hour,
                "direction": direction, "strength": strength,
                "level": level, "amount": amount,
                "result": result, "profit": profit,
            })

    return _aggregate(trades)


def _bucket(rows, key):
    out = {}
    for t in rows:
        b = out.setdefault(key(t), {"trades": 0, "wins": 0, "losses": 0, "ties": 0, "pl": 0.0})
        b["trades"] += 1
        b["pl"] += t["profit"]
        if t["result"] == "win":
            b["wins"] += 1
        elif t["result"] == "lose":
            b["losses"] += 1
        else:
            b["ties"] += 1
    for b in out.values():
        decided = b["wins"] + b["losses"]
        b["win_rate"] = round(b["wins"] / decided * 100, 1) if decided else None
        b["pl"] = round(b["pl"], 2)
    return dict(sorted(out.items()))


def _aggregate(trades):
    decided = [t for t in trades if t["result"] != "tie"]
    wins = sum(1 for t in decided if t["result"] == "win")
    return {
        "trades": len(trades),
        "wins": wins,
        "losses": len(decided) - wins,
        "ties": len(trades) - len(decided),
        "win_rate": round(wins / len(decided) * 100, 1) if decided else None,
        "pl": round(sum(t["profit"] for t in trades), 2),
        "by_strength": _bucket(trades, lambda t: t["strength"]),
        "by_asset": _bucket(trades, lambda t: t["asset"]),
        "by_hour": _bucket(trades, lambda t: t["hour"]),
        "trade_list": trades,
    }


def breakeven_win_rate(payout=0.86):
    """Minimum win rate for positive expectancy at the given payout."""
    return round(1 / (1 + payout) * 100, 1)
