"""
BrokerPort adapter over a raw IQ Option-shaped client.

Wraps either the real `iqoptionapi` client or the DemoBroker simulator —
both expose the same raw surface — and presents the narrow BrokerPort the
application layer expects. All the retry/instrument-switching machinery in
helpers/assets/trader stays behind this boundary.
"""
import logging

from . import assets as _assets
from . import helpers as _helpers
from . import trader as _trader

logger = logging.getLogger(__name__)


class IQOptionBroker:
    """Implements application.ports.BrokerPort."""

    def __init__(self, client):
        self.client = client

    def is_connected(self):
        return bool(self.client.check_connect())

    def balance(self, balance_type):
        return _helpers.get_balance(self.client, balance_type)

    def candles(self, asset, timeframe_seconds, count):
        return _helpers.get_candles(self.client, asset, timeframe_seconds, count)

    def payout(self, asset, duration_minutes):
        return _helpers.check_payout(self.client, asset, duration_minutes)

    def discover_assets(self, market_type):
        return _assets.discover_assets(self.client, market_type)

    def rank_assets(self, assets, duration_minutes, top_n, min_payout, market_type):
        return _assets.rank_assets_by_payout(
            self.client, assets, duration_minutes,
            top_n=top_n, min_payout=min_payout, market_type=market_type)

    def place_trades(self, orders, duration_minutes, style):
        return _trader.place_multiple_trades(self.client, orders, duration_minutes, style)

    def settle_trades(self, order_ids):
        return _trader.check_multiple_trade_results(self.client, order_ids)

    def recent_failures(self):
        """Aggregated trade-failure reasons from the placement machinery."""
        return _helpers.get_trade_failure_stats()
