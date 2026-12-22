"""How much to stake on each pick, in PHP.

While testing (and until the go-live gate passes), every stake is fixed: 1% of the starting
bankroll, rounded to the nearest 10 PHP and never below my book's minimum bet:

    10,000 PHP start -> 1% = 100 PHP;  7,000 -> 70 PHP;  12,000 -> 120 PHP;  7,250 -> 72.50 -> 70 PHP

The parlay's stake is worked out the same way from its own share. The day's stakes, singles
and the parlay together, stay within 6% of the current bankroll. Quarter Kelly comes with
version 2, after the gate passes, so asking for it now is refused.
"""

from __future__ import annotations

import math
from typing import Any

from src.data.errors import DataError


class StakeError(DataError):
    """A stake can't be worked out. The message says why and what to do."""


def round_to_10(amount: float) -> int:
    """The nearest 10 PHP, halves going up: 72.50 -> 70, 75 -> 80, 104.99 -> 100."""
    return int(math.floor(amount / 10 + 0.5) * 10)


def _check_mode(settings: Any) -> None:
    if settings.money.staking != "fixed":
        raise StakeError("Kelly staking comes with version 2, after the go-live gate passes and you agree. Set "
                         'money.staking = "fixed" in config/settings.toml.')


def fixed_stake(settings: Any, share: float | None = None) -> int:
    """A fixed stake: a share (default 1%) of the starting bankroll, to the nearest 10 PHP, at least the minimum bet."""
    share = settings.money.fixed_stake_share if share is None else share
    return max(round_to_10(settings.bankroll.starting_php * share), int(settings.money.min_bet_php))


def single_stake(settings: Any) -> int:
    _check_mode(settings)
    return fixed_stake(settings)


def parlay_stake(settings: Any) -> int:
    _check_mode(settings)
    return fixed_stake(settings, settings.money.parlay.stake_share)


def daily_cap(settings: Any, bankroll_now: float) -> float:
    """The most the day's stakes may add up to: 6% of the current bankroll."""
    return max(bankroll_now, 0.0) * settings.money.max_daily_stake_share
