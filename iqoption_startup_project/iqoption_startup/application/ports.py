"""
Ports (interfaces) the application layer depends on.

Infrastructure supplies the adapters: IQOptionBroker wraps the real client,
and the same adapter wraps the DemoBroker simulator. The engine never sees
either — only this protocol.
"""
from typing import Protocol, runtime_checkable


@runtime_checkable
class BrokerPort(Protocol):
    """Everything the trading engine needs from a broker."""

    def is_connected(self) -> bool:
        """True while the broker connection is alive."""
        ...

    def balance(self, balance_type: str) -> float:
        """Current balance for PRACTICE or REAL."""
        ...

    def candles(self, asset: str, timeframe_seconds: int, count: int) -> list:
        """Most recent OHLC candles, oldest first."""
        ...

    def payout(self, asset: str, duration_minutes: int) -> float:
        """Current payout percentage for the asset."""
        ...

    def discover_assets(self, market_type: str) -> list:
        """Open, tradeable asset names for the market type."""
        ...

    def rank_assets(self, assets: list, duration_minutes: int, top_n: int,
                    min_payout: float, market_type: str) -> list:
        """[(asset, payout), ...] sorted by payout descending."""
        ...

    def place_trades(self, orders: list, duration_minutes: int, style: str) -> list:
        """
        Place orders (dicts with asset/amount/action) concurrently.
        Returns order ids aligned with the input; None where placement failed.
        """
        ...

    def settle_trades(self, order_ids: list) -> list:
        """Wait for settlement; [(result, profit), ...] aligned with order_ids."""
        ...

    def recent_failures(self) -> dict:
        """Aggregated placement-failure reasons, for diagnostics."""
        ...
