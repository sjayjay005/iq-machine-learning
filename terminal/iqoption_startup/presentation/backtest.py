"""
Backtest runner: fetch historical candles from IQ Option and replay them
through the production signal scoring.

    python -m iqoption_startup.presentation.backtest [--assets A,B] [--days 5]

Requires .env credentials (any balance type — candle history is
account-agnostic). Fetched candles are cached under data/backtest/ so
re-runs and scenario sweeps don't refetch.
"""
import argparse
import json
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

from ..config import Credentials, DEFAULT_OTC_ASSETS
from ..domain import backtest as bt
from ..infrastructure.iqoption.connection import connect_to_iqoption

logging.basicConfig(level=logging.WARNING)
logger = logging.getLogger(__name__)

CACHE_DIR = Path(__file__).resolve().parents[2] / "data" / "backtest"


def fetch_history(api, asset, timeframe, total, chunk=1000):
    """Fetch `total` candles by walking backwards from now."""
    candles = {}
    end_ts = int(time.time())
    while len(candles) < total:
        batch = api.get_candles(asset, timeframe, min(chunk, total), end_ts)
        if not batch:
            break
        fresh = 0
        for c in batch:
            if c["from"] not in candles:
                candles[c["from"]] = c
                fresh += 1
        if fresh == 0:
            break
        end_ts = min(c["from"] for c in batch) - 1
    ordered = [candles[k] for k in sorted(candles)]
    return ordered


def load_or_fetch(api, asset, timeframe, total):
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache = CACHE_DIR / f"{asset}_{timeframe}s.json"
    if cache.exists():
        data = json.loads(cache.read_text())
        if len(data) >= total * 0.9:
            return data
    data = fetch_history(api, asset, timeframe, total)
    cache.write_text(json.dumps(data))
    return data


def fmt_bucket(title, bucket, min_trades=1):
    lines = [title]
    for key, b in bucket.items():
        if b["trades"] < min_trades:
            continue
        wr = f"{b['win_rate']}%" if b["win_rate"] is not None else "-"
        lines.append(f"  {str(key):>12}  {b['trades']:>5} trades  "
                     f"{b['wins']:>4}W/{b['losses']}L  {wr:>6}  P/L {b['pl']:+9.2f}")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Backtest the Bollinger strategy")
    parser.add_argument("--assets", default=",".join(DEFAULT_OTC_ASSETS))
    parser.add_argument("--days", type=float, default=5.0)
    parser.add_argument("--payout", type=float, default=0.86)
    args = parser.parse_args(argv)

    assets = [a.strip() for a in args.assets.split(",") if a.strip()]
    n2 = int(args.days * 24 * 3600 / 120)
    n5 = int(args.days * 24 * 3600 / 300)

    creds = Credentials.from_env()
    if not creds.is_set():
        print("Set IQ_OPTION_EMAIL / IQ_OPTION_PASSWORD in .env first.")
        return 1
    api = connect_to_iqoption(creds.email, creds.password)
    if not api:
        print("Could not connect to IQ Option.")
        return 1

    print(f"Fetching ~{args.days:g} days of history for {len(assets)} assets...")
    scans = {}
    for asset in assets:
        c2 = load_or_fetch(api, asset, 120, n2)
        c5 = load_or_fetch(api, asset, 300, n5)
        if len(c2) < bt.WINDOW * 2:
            print(f"  {asset}: insufficient history ({len(c2)} candles), skipping")
            continue
        span_h = (c2[-1]["from"] - c2[0]["from"]) / 3600
        print(f"  {asset}: {len(c2)} x 2m candles ({span_h:.1f}h), scanning...")
        scans[asset] = bt.scan(asset, c2, c5)

    if not scans:
        print("No data to backtest.")
        return 1

    print(f"\nBreakeven win rate at {args.payout*100:.0f}% payout: "
          f"{bt.breakeven_win_rate(args.payout)}%")

    live = bt.evaluate(scans, threshold=6, confirm=2, payout=args.payout, martingale=True)
    flat = bt.evaluate(scans, threshold=6, confirm=2, payout=args.payout, martingale=False)

    print("\n=== As configured live (threshold 6, confirm 2, martingale) ===")
    print(f"{live['trades']} trades  {live['wins']}W/{live['losses']}L/{live['ties']}T  "
          f"win rate {live['win_rate']}%  P/L {live['pl']:+.2f}")
    print("\n=== Flat $1 stakes (no martingale) ===")
    print(f"{flat['trades']} trades  {flat['wins']}W/{flat['losses']}L/{flat['ties']}T  "
          f"win rate {flat['win_rate']}%  P/L {flat['pl']:+.2f}")

    print("\n" + fmt_bucket("--- Win rate by signal strength (flat stakes) ---",
                            flat["by_strength"], min_trades=5))
    print("\n" + fmt_bucket("--- By asset ---", flat["by_asset"]))
    print("\n" + fmt_bucket("--- By hour of day (local) ---", flat["by_hour"], min_trades=5))

    print("\n=== Threshold / confirmation sweep (flat stakes) ===")
    print(f"{'threshold':>10} {'confirm':>8} {'trades':>7} {'win%':>6} {'P/L':>10}")
    for threshold in (5, 6, 7, 8):
        for confirm in (1, 2):
            r = bt.evaluate(scans, threshold=threshold, confirm=confirm,
                            payout=args.payout, martingale=False)
            wr = r["win_rate"] if r["win_rate"] is not None else "-"
            print(f"{threshold:>10} {confirm:>8} {r['trades']:>7} {wr:>6} {r['pl']:>+10.2f}")

    out = CACHE_DIR / f"report_{datetime.now().strftime('%Y%m%d_%H%M')}.json"
    slim_live = {k: v for k, v in live.items() if k != "trade_list"}
    slim_flat = {k: v for k, v in flat.items() if k != "trade_list"}
    out.write_text(json.dumps({"live": slim_live, "flat": slim_flat}, indent=2))
    print(f"\nFull report saved: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
