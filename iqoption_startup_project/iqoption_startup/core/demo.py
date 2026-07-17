"""
Demo broker: a drop-in stand-in for the IQ Option API client.

Synthesizes OHLC data from a seeded random walk and settles simulated binary
options against it. Lets the engine, CLI, and dashboard run end-to-end with no
credentials and no real money. A `speed` factor accelerates the simulated
clock to match the engine's scaled waits.
"""
import logging
import math
import random
import threading
import time

logger = logging.getLogger(__name__)

DEMO_ASSETS = {
    "EURUSD-OTC": (1.0850, 85),
    "GBPUSD-OTC": (1.2650, 82),
    "USDCHF-OTC": (0.8850, 80),
    "EURJPY-OTC": (161.50, 78),
    "NZDUSD-OTC": (0.5950, 77),
    "EURGBP-OTC": (0.8580, 75),
    "GBPCAD-OTC": (1.7350, 73),
}

_BASE_TF = 60  # internal candle resolution, seconds


class _AssetSim:
    """Deterministic random-walk candle generator at 1-minute resolution."""

    def __init__(self, name, start_price, seed):
        self.name = name
        self.rng = random.Random(seed)
        self.candles = []  # list of dicts, index = minutes since sim epoch
        self._last_close = start_price

    def _generate_to(self, idx):
        while len(self.candles) <= idx:
            i = len(self.candles)
            open_ = self._last_close
            # Slow sinusoidal regime + noise gives trends the strategy can find
            drift = math.sin(i / 25.0) * 0.0008
            noise = self.rng.gauss(0, 0.0012)
            close = open_ * (1 + drift + noise)
            spread = abs(self.rng.gauss(0, 0.0006)) * open_
            high = max(open_, close) + spread
            low = min(open_, close) - spread
            self.candles.append({
                "open": open_, "close": close, "max": high, "min": low,
                "volume": self.rng.randint(50, 500),
            })
            self._last_close = close

    def candle_at(self, idx):
        self._generate_to(idx)
        return self.candles[idx]

    def price_at(self, sim_seconds):
        """Interpolated price inside the minute candle covering sim_seconds."""
        idx = max(0, int(sim_seconds // _BASE_TF))
        candle = self.candle_at(idx)
        frac = (sim_seconds % _BASE_TF) / _BASE_TF
        return candle["open"] + (candle["close"] - candle["open"]) * frac


class DemoBroker:
    """Implements the subset of the IQ Option client the engine touches."""

    def __init__(self, balance=1000.0, speed=1.0, seed=None, warmup_seconds=4 * 3600):
        # Backdate the sim epoch so history exists the moment we start
        self._speed = max(speed, 0.01)
        self._epoch = time.time() - warmup_seconds / self._speed
        # Candle timestamps pretend one sim-second == one wall-second so
        # charts show evenly spaced, plausible times regardless of speed.
        self._ts_base = time.time() - warmup_seconds
        self._balance = balance
        self._balance_mode = "PRACTICE"
        self._orders = {}
        self._next_order_id = 1
        self._lock = threading.Lock()
        base_seed = seed if seed is not None else random.randrange(1 << 30)
        self._sims = {
            name: _AssetSim(name, price, base_seed + i)
            for i, (name, (price, _)) in enumerate(DEMO_ASSETS.items())
        }

    # -- simulated clock ----------------------------------------------------

    def _sim_now(self):
        return (time.time() - self._epoch) * self._speed

    # -- connection / account ----------------------------------------------

    def check_connect(self):
        return True

    def change_balance(self, balance_type):
        self._balance_mode = balance_type

    def get_balance_mode(self):
        return self._balance_mode

    def get_balance(self):
        with self._lock:
            return round(self._balance, 2)

    # -- market data ---------------------------------------------------------

    def update_ACTIVES_OPCODE(self):
        pass

    def get_all_open_time(self):
        return {"binary": {name: {"open": True} for name in DEMO_ASSETS}}

    def get_digital_current_profit(self, asset, duration):
        if asset in DEMO_ASSETS:
            return DEMO_ASSETS[asset][1]
        return False

    def get_all_profit(self):
        return {name: {"binary": payout / 100} for name, (_, payout) in DEMO_ASSETS.items()}

    def get_candles(self, asset, timeframe, count, end_ts=None):
        sim = self._sims.get(asset)
        if sim is None:
            return []
        # Aggregate 1-minute candles up to the requested timeframe
        per_candle = max(1, timeframe // _BASE_TF)
        now_idx = int(self._sim_now() // _BASE_TF)
        candles = []
        for c in range(count):
            end_idx = now_idx - (count - 1 - c) * per_candle
            start_idx = max(0, end_idx - per_candle + 1)
            if end_idx < 0:
                continue
            chunk = [sim.candle_at(i) for i in range(start_idx, end_idx + 1)]
            candles.append({
                "from": int(self._ts_base + start_idx * _BASE_TF),
                "open": chunk[0]["open"],
                "close": chunk[-1]["close"],
                "max": max(x["max"] for x in chunk),
                "min": min(x["min"] for x in chunk),
                "volume": sum(x["volume"] for x in chunk),
            })
        return candles

    # -- trading -------------------------------------------------------------

    def buy(self, amount, asset, action, duration):
        sim = self._sims.get(asset)
        if sim is None:
            return False, "asset not found"
        with self._lock:
            if amount > self._balance:
                return False, "not enough money"
            self._balance -= amount
            order_id = self._next_order_id
            self._next_order_id += 1
            now = self._sim_now()
            payout = DEMO_ASSETS[asset][1]
            self._orders[order_id] = {
                "asset": asset, "action": action, "amount": amount,
                "strike": sim.price_at(now), "expires": now + duration * 60,
                "payout": payout, "settled": False, "profit": 0.0,
            }
        logger.info(f"[demo] {action} {asset} {amount} -> order {order_id}")
        return True, order_id

    def buy_digital_spot(self, asset, amount, action, duration):
        return self.buy(amount, asset, action, duration)

    def _settle(self, order):
        expiry_price = self._sims[order["asset"]].price_at(order["expires"])
        strike = order["strike"]
        won = (expiry_price > strike) if order["action"] == "call" else (expiry_price < strike)
        if abs(expiry_price - strike) < 1e-9:
            profit = 0.0
            self._balance += order["amount"]  # tie: stake returned
        elif won:
            profit = round(order["amount"] * order["payout"] / 100, 2)
            self._balance += order["amount"] + profit
        else:
            profit = -order["amount"]
        order["settled"] = True
        order["profit"] = profit

    def get_async_order(self, order_id):
        with self._lock:
            order = self._orders.get(order_id)
            if not order or self._sim_now() < order["expires"]:
                return None
            if not order["settled"]:
                self._settle(order)
            return {"id": order_id, "profit": order["profit"]}

    def check_win_v3(self, order_id):
        with self._lock:
            order = self._orders.get(order_id)
            if not order:
                return 0
            if not order["settled"]:
                self._settle(order)
            return order["profit"]
