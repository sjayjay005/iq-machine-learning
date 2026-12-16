"""
Asset discovery and payout ranking.
"""
import logging
import threading
import time
from datetime import datetime

from ...config import (
    DEFAULT_OTC_ASSETS,
    DEFAULT_FOREX_ASSETS,
    DEFAULT_TOP_ASSETS_OTC,
    DEFAULT_TOP_ASSETS_FOREX,
)

logger = logging.getLogger(__name__)


def _run_with_timeout(fn, timeout, label):
    """Run fn in a daemon thread; return its result or raise TimeoutError."""
    result = {}

    def target():
        try:
            result["value"] = fn()
        except Exception as e:
            result["error"] = e

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        raise TimeoutError(f"{label} timed out after {timeout}s")
    if "error" in result:
        raise result["error"]
    return result.get("value")


def _validate_tradeable(api, asset, timeframe=120):
    """An asset is tradeable if we can pull at least one candle for it."""
    try:
        end_ts = int(datetime.now().timestamp())
        candles = api.get_candles(asset, timeframe, 1, end_ts)
        return bool(candles)
    except Exception as e:
        logger.warning(f"Asset {asset} validation failed: {e}")
        return False


def discover_assets(api, market_type="otc", max_total_time=60):
    """
    Find open, tradeable assets for the given market type.

    OTC discovery scans binary/turbo/digital markets for open *-OTC assets;
    forex discovery scans for open non-OTC assets (weekdays only). Falls back
    to sensible defaults when the API misbehaves.
    """
    want_otc = market_type != "forex"

    if not want_otc and datetime.now().weekday() >= 5:
        logger.warning("Forex/regular markets are closed on weekends.")
        return []

    defaults = DEFAULT_OTC_ASSETS if want_otc else DEFAULT_FOREX_ASSETS
    start = time.time()

    if want_otc:
        try:
            _run_with_timeout(api.update_ACTIVES_OPCODE, 15, "update_ACTIVES_OPCODE")
        except Exception as e:
            logger.warning(f"Proceeding without ACTIVES update: {e}")

    try:
        all_assets = _run_with_timeout(api.get_all_open_time, 20, "get_all_open_time")
        if all_assets is None:
            raise ValueError("get_all_open_time returned None")
    except Exception as e:
        logger.error(f"Could not list open assets ({e}); using defaults: {defaults}")
        return list(defaults)

    found = []
    for market_key in ("binary", "turbo", "digital"):
        if market_key not in all_assets:
            continue
        for asset, info in all_assets[market_key].items():
            if time.time() - start > max_total_time:
                logger.warning(f"Discovery timeout; returning {len(found)} assets")
                return found or list(defaults)
            if ("OTC" in asset) != want_otc:
                continue
            if not (isinstance(info, dict) and info.get("open", False)):
                continue
            if asset in found:
                continue
            if _validate_tradeable(api, asset):
                found.append(asset)
                logger.info(f"Found valid asset: {asset} ({market_key})")

    logger.info(f"Found {len(found)} {'OTC' if want_otc else 'regular'} assets")
    return found or list(defaults)


def rank_assets_by_payout(api, assets, duration, top_n=10, min_payout=70,
                          market_type="otc", max_total_time=30):
    """
    Return the top N assets as (asset, payout) sorted by payout descending,
    keeping only those at or above min_payout. Falls back to estimated
    defaults when the API gives us nothing.
    """
    defaults = DEFAULT_TOP_ASSETS_FOREX if market_type == "forex" else DEFAULT_TOP_ASSETS_OTC
    payouts = []
    start = time.time()

    for asset in assets:
        if time.time() - start > max_total_time:
            logger.warning(f"Payout ranking timeout after {len(payouts)} assets")
            break
        try:
            payout = api.get_digital_current_profit(asset, duration)
            if payout is False:
                all_profit = api.get_all_profit()
                if asset in all_profit:
                    for mk in ("binary", "turbo"):
                        if mk in all_profit[asset]:
                            payout = max(payout or 0, all_profit[asset][mk] * 100)
            if payout and payout >= min_payout:
                payouts.append((asset, payout))
                logger.info(f"Asset {asset} qualified with payout {payout}%")
            else:
                logger.info(f"Asset {asset} disqualified (payout {payout}%)")
        except Exception as e:
            logger.warning(f"Error checking payout for {asset}: {e}")

    payouts.sort(key=lambda x: x[1], reverse=True)
    top = payouts[:top_n]
    if not top:
        logger.warning("No assets met the payout requirement; using estimated defaults")
        return list(defaults)
    return top
