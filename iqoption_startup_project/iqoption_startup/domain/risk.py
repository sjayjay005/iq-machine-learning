"""
Risk management: martingale sizing, per-asset cooldowns, adaptive defense
modes, and session stop conditions. Pure state machines — no API access.
"""
import logging
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


@dataclass
class AdaptiveMode:
    """Raise the signal threshold as consecutive losing rounds stack up."""
    consecutive_loss_rounds: int = 0

    @property
    def threshold(self):
        if self.consecutive_loss_rounds <= 1:
            return 6
        if self.consecutive_loss_rounds == 2:
            return 7
        return 8

    @property
    def label(self):
        if self.consecutive_loss_rounds == 0:
            return "Normal (threshold 6/10)"
        if self.consecutive_loss_rounds == 1:
            return "Cautious (threshold 6/10)"
        if self.consecutive_loss_rounds == 2:
            return "Defense (threshold 7/10)"
        return "High-Defense (threshold 8/10, martingale paused)"

    @property
    def martingale_paused(self):
        return self.consecutive_loss_rounds >= 3

    @property
    def wants_cooldown(self):
        """60s cool-down on every other round from the third loss round on."""
        return self.consecutive_loss_rounds >= 3 and self.consecutive_loss_rounds % 2 == 1

    def record_round(self, wins, losses):
        """Returns the previous streak length if a streak just ended, else None."""
        if losses > wins:
            self.consecutive_loss_rounds += 1
            return None
        ended = self.consecutive_loss_rounds if self.consecutive_loss_rounds > 0 else None
        self.consecutive_loss_rounds = 0
        return ended


@dataclass
class MartingaleManager:
    """Per-asset martingale levels with strength gating and loss-cap cooldowns."""
    base_amount: float
    factor: float = 2.5
    max_level: int = 2
    min_strength_to_escalate: int = 7
    levels: dict = field(default_factory=dict)        # asset -> level
    amounts: dict = field(default_factory=dict)       # asset -> next amount
    consecutive_losses: dict = field(default_factory=dict)

    def amount_for(self, asset):
        return self.amounts.get(asset, self.base_amount)

    def level_for(self, asset):
        return self.levels.get(asset, 1)

    def ensure_tracked(self, asset):
        self.levels.setdefault(asset, 1)
        self.amounts.setdefault(asset, self.base_amount)

    def on_cooldown(self, asset):
        return self.consecutive_losses.get(asset, 0) >= 2

    def clear_cooldown(self, asset):
        self.consecutive_losses[asset] = 0

    def record_win(self, asset):
        self.consecutive_losses[asset] = 0
        self.levels[asset] = 1
        self.amounts[asset] = self.base_amount
        return {"action": "reset", "level": 1, "amount": self.base_amount}

    def record_loss(self, asset, signal_strength, defense_mode_paused):
        """Update sizing after a loss; returns a description of what happened."""
        self.consecutive_losses[asset] = self.consecutive_losses.get(asset, 0) + 1

        if self.consecutive_losses[asset] >= 2:
            self.levels[asset] = 1
            self.amounts[asset] = self.base_amount
            return {"action": "loss_cap_reset", "level": 1, "amount": self.base_amount}
        if defense_mode_paused:
            return {"action": "paused", "level": self.level_for(asset),
                    "amount": self.amount_for(asset)}
        if signal_strength < self.min_strength_to_escalate:
            self.levels[asset] = 1
            self.amounts[asset] = self.base_amount
            return {"action": "weak_signal_reset", "level": 1, "amount": self.base_amount}

        current = self.level_for(asset)
        if current < self.max_level:
            new_level = current + 1
            self.levels[asset] = new_level
            self.amounts[asset] = self.base_amount * (self.factor ** (new_level - 1))
            return {"action": "escalated", "level": new_level, "amount": self.amounts[asset]}
        return {"action": "at_max", "level": current, "amount": self.amount_for(asset)}

    def snapshot(self):
        return {
            asset: {"level": self.levels[asset], "next_amount": round(self.amounts.get(asset, self.base_amount), 2)}
            for asset in self.levels
        }


@dataclass
class SessionLimits:
    """Stop-loss floor and profit target derived from the starting balance."""
    starting_balance: float
    stop_loss_pct: float = 0.70
    profit_target_pct: float = 1.20

    @property
    def stop_loss_floor(self):
        return round(self.starting_balance * self.stop_loss_pct, 2)

    @property
    def profit_target(self):
        return round(self.starting_balance * self.profit_target_pct, 2)

    def check(self, balance):
        """Returns a stop reason ('stop_loss' | 'profit_target') or None."""
        if balance <= self.stop_loss_floor:
            return "stop_loss"
        if balance >= self.profit_target:
            return "profit_target"
        return None


def noisy_window_wait(now):
    """
    Seconds to wait if `now` falls in a noisy minute window around
    hour/half-hour boundaries (:55-:05 and :25-:35); 0 if the window is clean.
    """
    m, s = now.minute, now.second
    if m >= 55:
        return max((65 - m) * 60 - s, 0)
    if m <= 5:
        return max((6 - m) * 60 - s, 0)
    if 25 <= m <= 35:
        return max((36 - m) * 60 - s, 0)
    return 0
