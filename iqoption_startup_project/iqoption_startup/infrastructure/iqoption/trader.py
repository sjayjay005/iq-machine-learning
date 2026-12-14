"""
Trade placement and settlement.

One `place_option_trade` implementation covers binary, blitz/turbo, and
digital options — they only differ in instrument preference order. The three
old copy-pasted helpers survive as one-line wrappers for compatibility.
"""
import concurrent.futures
import logging
import os
import threading
import time

from .helpers import (
    check_asset_open,
    get_balance,
    pre_trade_check,
    switch_to_available_instrument,
    track_trade_failure,
)

logger = logging.getLogger(__name__)

# Serialize concurrent api.buy() calls — the IQ Option WebSocket returns one
# response per socket, and concurrent buys from multiple threads can cross wires.
_api_trade_lock = threading.Lock()

INSTRUMENT_PREFERENCES = {
    "binary": ["binary", "turbo", "digital"],
    "blitz": ["turbo", "binary", "digital"],
    "digital": ["digital", "binary", "turbo"],
}

_FAILURE_PATTERNS = [
    ("suspended", "asset_suspended"),
    ("market closed", "market_closed"),
    ("asset not found", "asset_not_found"),
    ("not enough money", "insufficient_balance"),
    ("api error", "api_error"),
]


def _categorize_failure(error_msg):
    if isinstance(error_msg, str):
        lowered = error_msg.lower()
        for pattern, reason in _FAILURE_PATTERNS:
            if pattern in lowered:
                return reason
    return "unknown_error"


def _ensure_balance_mode(api, asset):
    balance_type = os.getenv("DEFAULT_BALANCE_TYPE", "PRACTICE")
    current = api.get_balance_mode()
    if current != balance_type:
        logger.info(f"Changing balance mode {current} -> {balance_type}")
        try:
            api.change_balance(balance_type)
            time.sleep(1)
        except Exception as e:
            track_trade_failure(asset, "balance_mode_error", str(e))
            return False
    return True


def place_option_trade(api, asset, amount, action, duration,
                       style="binary", preferred_instruments=None):
    """
    Place an option trade with pre-checks, instrument switching, and retries.

    Args:
        style: "binary" | "blitz" | "digital" — sets instrument preference order
    Returns:
        tuple: (success, order_id)
    """
    logger.info(f"Placing {style} {action} trade on {asset} for {amount} ({duration}m)")

    if not _ensure_balance_mode(api, asset):
        return False, None

    is_valid, reason = pre_trade_check(api, asset, amount)
    if not is_valid:
        logger.error(f"Pre-trade check failed for {asset}: {reason}")
        track_trade_failure(asset, reason, f"Pre-trade check failed: {reason}")
        return False, None

    if preferred_instruments is None:
        preferred_instruments = INSTRUMENT_PREFERENCES.get(style, INSTRUMENT_PREFERENCES["binary"])

    try:
        original_asset = asset
        asset, instrument_type = switch_to_available_instrument(api, asset, preferred_instruments)
        if original_asset != asset:
            logger.warning(f"Asset switched {original_asset} -> {asset} ({instrument_type})")
            track_trade_failure(original_asset, "asset_switched",
                                f"Switched to {asset} in {instrument_type} market")
    except Exception as e:
        track_trade_failure(asset, "instrument_error", str(e))
        return False, None

    max_retries = 3
    retry_delay = 2
    for attempt in range(max_retries):
        try:
            with _api_trade_lock:
                if instrument_type == "digital":
                    success, order_id = api.buy_digital_spot(asset, amount, action, duration)
                else:
                    success, order_id = api.buy(amount, asset, action, duration)

            if success:
                logger.info(f"Trade placed on {instrument_type}. Order ID: {order_id}")
                return True, order_id

            error_msg = order_id if order_id else "Unknown error"
            failure_reason = _categorize_failure(error_msg)
            track_trade_failure(asset, failure_reason, error_msg)
            logger.error(f"Trade failed: {error_msg}")
            if failure_reason == "asset_suspended":
                logger.warning(f"Asset {asset} suspended; not retrying.")
                return False, None
        except Exception as e:
            track_trade_failure(asset, "exception", str(e))
            logger.error(f"Exception during trade placement: {e}")

        if attempt < max_retries - 1:
            logger.info(f"Retrying in {retry_delay}s (attempt {attempt + 1}/{max_retries})")
            time.sleep(retry_delay)
            retry_delay *= 2

    track_trade_failure(asset, "max_retries_exceeded", f"Failed after {max_retries} attempts")
    return False, None


def place_binary_option_trade(api, asset, amount, action, duration, preferred_instruments=None):
    return place_option_trade(api, asset, amount, action, duration, "binary", preferred_instruments)


def place_blitz_option_trade(api, asset, amount, action, duration, preferred_instruments=None):
    return place_option_trade(api, asset, amount, action, duration, "blitz", preferred_instruments)


def place_digital_option_trade(api, asset, amount, action, duration, preferred_instruments=None):
    return place_option_trade(api, asset, amount, action, duration, "digital", preferred_instruments)


def place_multiple_trades(api, orders, duration, style="binary"):
    """
    Place several trades concurrently.

    Args:
        orders: list of dicts with asset/amount/action keys
    Returns:
        list of order_ids aligned with `orders` (None where placement failed)
    """
    order_ids = [None] * len(orders)
    open_orders = []
    for i, order in enumerate(orders):
        if check_asset_open(api, order["asset"]):
            open_orders.append((i, order))
        else:
            logger.error(f"Asset {order['asset']} not open for trading, skipping")
    if not open_orders:
        return order_ids

    pool = concurrent.futures.ThreadPoolExecutor(max_workers=min(10, len(open_orders)))
    futures = {
        pool.submit(place_option_trade, api, o["asset"], o["amount"],
                    o["action"], duration, style): i
        for i, o in open_orders
    }
    try:
        # Hard cap on the whole round so one wedged API call can never
        # freeze the engine; unfinished placements count as failed.
        for future in concurrent.futures.as_completed(futures, timeout=240):
            idx = futures[future]
            try:
                success, order_id = future.result()
                if success and order_id is not None:
                    order_ids[idx] = order_id
            except Exception as e:
                logger.error(f"Trade thread for {orders[idx]['asset']} raised: {e}")
    except concurrent.futures.TimeoutError:
        stuck = [orders[i]["asset"] for f, i in futures.items() if not f.done()]
        logger.error(f"Placement timed out; abandoning stuck orders: {stuck}")
        for asset in stuck:
            track_trade_failure(asset, "placement_timeout", "no response within 240s")
    finally:
        pool.shutdown(wait=False)
    return order_ids


def check_trade_result(api, order_id, timeout=120):
    """
    Wait for an order to settle and return (result, profit).
    result is "win" | "lose" | "tie" | "error".
    """
    logger.info(f"Checking result for order {order_id}")
    start = time.time()
    while api.get_async_order(order_id) is None:
        if time.time() - start > timeout:
            logger.error(f"Timed out waiting for order {order_id} to settle")
            return "error", 0
        time.sleep(1)

    result = api.check_win_v3(order_id)
    if result > 0:
        return "win", result
    if result == 0:
        return "tie", result
    return "lose", result


def check_multiple_trade_results(api, order_ids):
    """Check several orders concurrently; returns [(result, profit), ...] aligned."""
    results = [("pending", 0)] * len(order_ids)
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(10, len(order_ids))) as pool:
        futures = {pool.submit(check_trade_result, api, oid): i
                   for i, oid in enumerate(order_ids) if oid is not None}
        for future in concurrent.futures.as_completed(futures):
            idx = futures[future]
            try:
                results[idx] = future.result()
            except Exception as e:
                logger.error(f"Result check for order {order_ids[idx]} raised: {e}")
                results[idx] = ("error", 0)
    for i, oid in enumerate(order_ids):
        if oid is None:
            results[i] = ("failed", 0)
    return results
