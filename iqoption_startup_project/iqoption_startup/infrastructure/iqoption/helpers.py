"""
IQ Option API utility functions: asset/instrument availability, balance,
candles, payouts, pre-trade checks, and trade-failure tracking.

Trade placement lives in iqoption_startup.infrastructure.iqoption.trader; the old helper
names are still importable from here for compatibility.
"""
import os
import logging
import threading
from datetime import datetime
from collections import defaultdict, Counter

logger = logging.getLogger(__name__)

# Global dictionary to track trade failures
_trade_failures = defaultdict(list)
_trade_failures_lock = threading.Lock()  # Lock for thread safety

# Old import sites expect trade placement here; forward to execution.trader
# lazily to avoid a circular import (trader imports the checks below).
_MOVED_TO_TRADER = {
    "place_binary_option_trade",
    "place_blitz_option_trade",
    "place_digital_option_trade",
    "place_option_trade",
    "check_trade_result",
}


def __getattr__(name):
    if name in _MOVED_TO_TRADER:
        from . import trader
        return getattr(trader, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def check_asset_open(api, asset, market_type=None):
    """
    Check if an asset is open for trading

    Args:
        api (IQ_Option): API instance
        asset (str): Asset name (e.g., "EURUSD")
        market_type (str, optional): Specific market type to check (e.g., "binary", "turbo", "digital")

    Returns:
        bool: True if asset is open, False otherwise
    """
    try:
        all_assets = api.get_all_open_time()

        # If market_type is specified, only check that market
        if market_type:
            if market_type in all_assets and asset in all_assets[market_type]:
                is_open = all_assets[market_type][asset]["open"]
                logger.info(f"Asset {asset} in {market_type} market is {'open' if is_open else 'closed'}")
                return is_open
            else:
                logger.warning(f"Asset {asset} not found in {market_type} market")
                return False

        # Only iterate known market types — skip keys like "underlying" that aren't market dicts
        known_markets = {"binary", "turbo", "digital", "forex"}
        for market in all_assets:
            if market not in known_markets:
                continue
            if asset in all_assets[market]:
                asset_data = all_assets[market][asset]
                if not isinstance(asset_data, dict):
                    continue
                is_open = asset_data.get("open", False)
                logger.info(f"Asset {asset} in {market} market is {'open' if is_open else 'closed'}")
                return is_open

        logger.warning(f"Asset {asset} not found in any market")
        return False
    except Exception as e:
        logger.error(f"Error checking if asset {asset} is open: {str(e)}")
        # Assume the asset is open if we can't determine its status
        # This allows the strategy to attempt to trade even if we can't check asset status
        logger.warning(f"Assuming asset {asset} is open due to error checking status")
        return True


def switch_to_available_instrument(api, asset, preferred_instruments=None):
    """
    Check if an asset is available in preferred instrument types and switch to another if not

    Args:
        api (IQ_Option): API instance
        asset (str): Asset name (e.g., "EURUSD")
        preferred_instruments (list, optional): List of preferred instrument types in order of preference
                                               (e.g., ["binary", "turbo", "digital"])
                                               Defaults to ["binary", "turbo", "digital"]

    Returns:
        tuple: (asset_name, instrument_type) - The asset name and instrument type to use
    """
    # Get configuration from environment variables
    allow_otc = os.getenv("ALLOW_OTC_TRADING", "True").lower() == "true"
    prefer_forex = os.getenv("PREFER_FOREX", "True").lower() == "true"

    # Handle invalid asset name
    if asset == "underlying" or not asset:
        logger.warning(f"Invalid asset name: '{asset}'. Switching to default asset.")
        asset = os.getenv("DEFAULT_ASSET", "EURUSD")

    if preferred_instruments is None:
        if prefer_forex:
            # If forex is preferred, prioritize forex instruments
            preferred_instruments = ["forex", "binary", "turbo", "digital"]
        else:
            preferred_instruments = ["binary", "turbo", "digital", "forex"]

    try:
        all_assets = api.get_all_open_time()

        # First check if the asset is available in any of the preferred instruments
        for instrument in preferred_instruments:
            # Skip if the instrument type is not in all_assets
            if instrument not in all_assets:
                continue

            # Check regular version
            if asset in all_assets[instrument]:
                asset_data = all_assets[instrument][asset]
                if isinstance(asset_data, dict) and asset_data.get("open", False):
                    logger.info(f"Asset {asset} is available in {instrument} market")
                    return asset, instrument

            # Check OTC version if allowed
            if allow_otc:
                otc_asset = f"{asset}-OTC"
                if otc_asset in all_assets[instrument]:
                    otc_data = all_assets[instrument][otc_asset]
                    if isinstance(otc_data, dict) and otc_data.get("open", False):
                        logger.info(f"Switching to OTC version: {otc_asset} in {instrument} market")
                        return otc_asset, instrument

        # If we get here, try to find any open asset in the preferred instruments
        for instrument in preferred_instruments:
            if instrument not in all_assets:
                continue

            for available_asset in all_assets[instrument]:
                # Skip OTC assets if not allowed
                if "-OTC" in available_asset and not allow_otc:
                    continue

                asset_data = all_assets[instrument][available_asset]
                if isinstance(asset_data, dict) and asset_data.get("open", False):
                    logger.info(f"Switching to available asset: {available_asset} in {instrument} market")
                    return available_asset, instrument

        # If we get here, no suitable asset was found
        logger.warning(f"No suitable asset found in any of the preferred instruments: {preferred_instruments}")
        return asset, preferred_instruments[0]  # Return the original asset and first preferred instrument
    except Exception as e:
        logger.error(f"Error finding available instrument for asset {asset}: {str(e)}")
        # Return the original asset and first preferred instrument as fallback
        logger.warning(f"Using original asset {asset} with {preferred_instruments[0]} due to error checking availability")
        return asset, preferred_instruments[0]


def get_balance(api, balance_type="PRACTICE"):
    """
    Get account balance

    Args:
        api (IQ_Option): API instance
        balance_type (str): Balance type ("PRACTICE" or "REAL")

    Returns:
        float: Account balance
    """
    api.change_balance(balance_type)
    balance = api.get_balance()
    logger.info(f"{balance_type} balance: {balance}")
    return balance


def get_candles(api, asset, timeframe, count, end_time=None):
    """
    Get historical candles for an asset

    Args:
        api (IQ_Option): API instance
        asset (str): Asset name (e.g., "EURUSD")
        timeframe (int): Candle timeframe in seconds (e.g., 60 for 1 minute)
        count (int): Number of candles to get
        end_time (datetime, optional): End time for the candles. Defaults to now.

    Returns:
        list: List of candle data
    """
    if end_time is None:
        end_time = datetime.now()

    end_timestamp = int(end_time.timestamp())

    logger.info(f"Getting {count} candles for {asset} with {timeframe}s timeframe")
    candles = api.get_candles(asset, timeframe, count, end_timestamp)

    logger.info(f"Retrieved {len(candles)} candles")
    return candles


def check_payout(api, asset, duration):
    """
    Check the payout percentage for an asset

    Args:
        api (IQ_Option): API instance
        asset (str): Asset name (e.g., "EURUSD")
        duration (int): Trade duration in minutes

    Returns:
        float: Payout percentage
    """
    logger.info(f"Checking payout for {asset} with {duration}m expiry")

    def _binary_fallback():
        all_profit = api.get_all_profit()
        if asset in all_profit:
            # all_profit is a nested dict with keys "binary" and "turbo"
            for market in ("binary", "turbo"):
                if market in all_profit[asset]:
                    return all_profit[asset][market] * 100  # Convert to percentage
        logger.warning(f"Could not get payout for {asset}")
        return 0

    try:
        # Try to get digital profit (payout)
        payout = api.get_digital_current_profit(asset, duration)
        if payout is False:
            payout = _binary_fallback()
    except Exception as e:
        logger.error(f"Error getting payout: {str(e)}")
        payout = _binary_fallback()

    logger.info(f"Payout for {asset}: {payout}%")
    return payout


def track_trade_failure(asset, reason, details=None):
    """
    Track a trade failure with its reason and details

    Args:
        asset (str): Asset name
        reason (str): Reason for failure (e.g., "asset_closed", "connection_error", "unknown_error")
        details (str, optional): Additional details about the failure
    """
    with _trade_failures_lock:
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _trade_failures[asset].append({
            "timestamp": timestamp,
            "reason": reason,
            "details": details or "No details provided"
        })
    logger.warning(f"Trade failure tracked: {asset} - {reason} - {details or 'No details'}")


def get_trade_failure_stats(asset=None):
    """
    Get statistics on trade failures

    Args:
        asset (str, optional): Asset name to filter by. If None, returns stats for all assets.

    Returns:
        dict: Statistics on trade failures
    """
    with _trade_failures_lock:
        if asset:
            failures = _trade_failures.get(asset, [])
            reasons = Counter([f["reason"] for f in failures])
            return {
                "asset": asset,
                "total_failures": len(failures),
                "reasons": dict(reasons),
                "failures": failures
            }
        else:
            all_stats = {}
            all_reasons = Counter()
            total_failures = 0

            for asset_name, failures in _trade_failures.items():
                reasons = Counter([f["reason"] for f in failures])
                all_reasons.update(reasons)
                total_failures += len(failures)
                all_stats[asset_name] = {
                    "total_failures": len(failures),
                    "reasons": dict(reasons),
                    # raw broker responses are the only way to diagnose
                    # rejections that don't match a known pattern
                    "recent_details": [f["details"] for f in failures[-3:]],
                }

            return {
                "total_failures": total_failures,
                "reasons": dict(all_reasons),
                "assets": all_stats
            }


def pre_trade_check(api, asset, amount, balance_type=None):
    """
    Perform pre-trade checks to ensure the trade can be placed

    Args:
        api (IQ_Option): API instance
        asset (str): Asset name
        amount (float): Trade amount
        balance_type (str, optional): Balance type ("PRACTICE" or "REAL")

    Returns:
        tuple: (is_valid, reason)
    """
    # Check if API is connected
    if not api.check_connect():
        return False, "connection_lost"

    # Check if asset is open for trading
    if not check_asset_open(api, asset):
        return False, "asset_closed"

    # Check if balance is sufficient
    if balance_type is None:
        balance_type = os.getenv("DEFAULT_BALANCE_TYPE", "PRACTICE")

    try:
        balance = get_balance(api, balance_type)
        if balance < amount:
            return False, "insufficient_balance"
    except Exception as e:
        logger.error(f"Error checking balance: {str(e)}")
        return False, "balance_check_error"

    return True, "ok"


def display_trade_failure_stats():
    """
    Display statistics on trade failures to help diagnose issues
    """
    stats = get_trade_failure_stats()

    if stats["total_failures"] == 0:
        print("\n=== No Trade Failures Recorded ===")
        return

    print("\n=== Trade Failure Statistics ===")
    print(f"Total failures: {stats['total_failures']}")

    print("\nFailure reasons:")
    for reason, count in sorted(stats["reasons"].items(), key=lambda x: x[1], reverse=True):
        print(f"  {reason}: {count} occurrences")

    print("\nFailures by asset:")
    for asset, asset_stats in sorted(stats["assets"].items(), key=lambda x: x[1]["total_failures"], reverse=True):
        print(f"\n  {asset}: {asset_stats['total_failures']} failures")
        print("  Reasons:")
        for reason, count in sorted(asset_stats["reasons"].items(), key=lambda x: x[1], reverse=True):
            print(f"    {reason}: {count} occurrences")

    print("\nRecommendations based on failures:")
    recommendations = []

    if stats["reasons"].get("connection_lost", 0) > 0:
        recommendations.append("- Check your internet connection stability")
    if stats["reasons"].get("insufficient_balance", 0) > 0:
        recommendations.append("- Ensure your account has sufficient balance for trading")
    if stats["reasons"].get("market_closed", 0) > 0 or stats["reasons"].get("asset_closed", 0) > 0:
        recommendations.append("- Try trading during market hours or use OTC assets")
    if stats["reasons"].get("asset_switched", 0) > 0:
        recommendations.append("- Some assets were switched to alternatives. Check if your preferred assets are available")
    if stats["reasons"].get("api_error", 0) > 0:
        recommendations.append("- API errors detected. The IQ Option API might be experiencing issues")
    if stats["total_failures"] > 0:
        recommendations.append("- Consider using different assets or trading at different times")

    if recommendations:
        for rec in recommendations:
            print(rec)
    else:
        print("  No specific recommendations available")


def display_available_assets(api):
    """
    Display available assets for trading

    Args:
        api (IQ_Option): API instance
    """
    logger.info("Fetching available assets...")
    try:
        all_assets = api.get_all_open_time()

        print("\n=== Available Assets ===")
        for market_type in all_assets:
            if not all_assets[market_type]:  # Skip empty markets
                continue

            print(f"\n{market_type.upper()} MARKET:")
            open_assets = []

            for asset in all_assets[market_type]:
                try:
                    if all_assets[market_type][asset]["open"]:
                        open_assets.append(asset)
                except (KeyError, TypeError):
                    continue

            # Print in columns
            if open_assets:
                open_assets.sort()
                for i in range(0, len(open_assets), 3):
                    row = open_assets[i:i + 3]
                    print("  ".join(f"{asset:<10}" for asset in row))
            else:
                print("  No open assets")
    except Exception as e:
        logger.error(f"Error fetching available assets: {str(e)}")
        print("Unable to fetch available assets at this time. Please try again later.")

        # Display default assets as fallback
        print("\n=== Default Assets (Fallback) ===")
        default_markets = {
            "FOREX": ["EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "EURGBP"],
            "OTC": ["EURUSD-OTC", "EURGBP-OTC", "USDCHF-OTC", "EURJPY-OTC", "NZDUSD-OTC", "GBPUSD-OTC", "GBPCAD-OTC"]
        }

        for market_type, assets in default_markets.items():
            print(f"\n{market_type} MARKET:")
            assets.sort()
            for i in range(0, len(assets), 3):
                row = assets[i:i + 3]
                print("  ".join(f"{asset:<10}" for asset in row))
