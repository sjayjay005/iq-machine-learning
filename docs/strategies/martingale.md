# Martingale Strategy Simulator

**Module:** `iqoption_startup_project/iqoption_startup/strategies/martingale.py`

## Overview

An interactive command-line simulator for the Martingale position-sizing method. It does **not** execute live trades — it simulates trade outcomes that you enter manually, tracking capital through each round.

Useful for understanding how the Martingale system behaves over a sequence of wins and losses before applying it to a live strategy.

## How It Works

The simulator uses a two-level betting system:

1. **Level 1 bet** — your base bet size
2. **Level 2 bet** — an increased bet (2.5× the Level 1 amount) placed after a loss to recover the previous loss and still produce a target profit

On a win at Level 1: collect 80% profit, reset to Level 1.  
On a loss at Level 1: move to Level 2.  
On a win at Level 2: collect profit that covers the Level 1 loss and meets the original target, reset to Level 1.  
On a second consecutive loss: stay at Level 2 and check for sufficient capital to continue.

## Betting Table

| Target Level | Level 1 Bet | Level 2 Bet | Level 1 Profit | Net Profit After L1 Loss + L2 Win |
|---|---|---|---|---|
| $1 | $1.00 | $2.50 | $0.80 | $1.00 |
| $5 | $5.00 | $12.50 | $4.00 | $5.00 |
| $50 | $50.00 | $125.00 | $40.00 | $50.00 |
| $300 | $300.00 | $750.00 | $240.00 | $300.00 |

## Running the Simulator

```bash
cd iqoption_startup_project
python -m iqoption_startup.cli --strategy martingale
```

Or directly:

```python
from iqoption_startup.strategies.martingale import run_strategy
run_strategy()
```

The simulator will prompt for:
1. Starting capital
2. Target level ($1, $5, $50, or $300)
3. Number of trades to simulate

Then for each trade, enter `Win` or `Loss`. The simulator tracks capital and stops if funds run out.

## Risk Warning

The Martingale system requires exponentially increasing bet sizes after losses. A streak of consecutive losses can wipe out a large capital base rapidly. **This simulator exists to illustrate that risk, not to encourage use of this method with real money.**

- Consecutive losses grow the required bet size quickly
- Capital requirements are not bounded — a long losing streak will exceed any finite account
- Returns per successful round are fixed while potential losses are unbounded

Always test with practice funds. Never apply Martingale sizing to live trading without fully understanding the downside scenario.
