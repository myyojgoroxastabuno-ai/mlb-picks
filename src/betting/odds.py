"""Odds math in one place: what a price says about a chance, and the bookmaker's margin.

Every price here is decimal odds: 1.95 pays 1.95 pesos for each peso staked, stake included.

    implied chance   1 / price: 1.95 -> 51.3%. A bookmaker's two sides add up to more than
                     100%; the extra is its margin ("vig"), its built-in profit.
    no-vig chances   each side's implied chance divided by their total, so they add up to
                     100%: [1.91, 1.91] -> [50%, 50%]. This is the market's honest opinion.

The functions that Phase 2 already uses for the odds history live in
src/data/odds_history.py and are re-used here, so there is one version of each formula.
"""

from __future__ import annotations

from collections.abc import Sequence

from src.data.odds_history import (
    OddsError,
    american_to_decimal,
    fair_price,
    no_vig_chances,
    price_ok,
)

__all__ = ["OddsError", "american_to_decimal", "fair_price", "implied_chance", "margin", "no_vig_chances",
           "price_ok", "worse_price"]


def implied_chance(price: float) -> float:
    """The chance a price stands for, margin included: 1.95 -> 0.5128."""
    if not price_ok(price):
        raise OddsError(f"Decimal odds of {price} aren't a real price: they run from 1.01 to 50.")
    return 1 / price


def margin(prices: Sequence[float]) -> float:
    """The bookmaker's margin on a market: the sides' implied chances add up to 1 + this. [1.91, 1.91] -> 0.047."""
    return sum(implied_chance(p) for p in prices) - 1


def worse_price(price: float, worse_by: float) -> float:
    """A reference price made worse, standing in for my book's until I type it: 2.00 made 3% worse -> 1.94.

    Setting money.reference_odds_worse_by. My book usually pays a little less than the
    reference bookmakers, so an edge has to survive this haircut to count.
    """
    if not 0 <= worse_by < 1:
        raise OddsError(f"A haircut of {worse_by} isn't a share between 0 and 1.")
    return round(price * (1 - worse_by), 4)
