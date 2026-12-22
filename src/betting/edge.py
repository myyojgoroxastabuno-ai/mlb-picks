"""Edge, the lowest odds worth taking, and one side of a game at a price.

    edge         = blended chance x decimal odds - 1      0.53 x 1.95 - 1 = 0.0335, a 3.35% edge
    minimum odds = (1 + edge threshold) / blended chance   1.03 / 0.53 = 1.9434, shown as 1.95

The minimum odds are shown rounded up to the next 0.01, so any price at or above the number
shown clears the bar (1.94 would give 0.53 x 1.94 - 1 = 2.8%, below 3%).

The price is my book's once I type it in with /odds; until then it is the reference price
(the middle bookmaker at 3 PM) made 3% worse: 1.95 becomes 1.95 x 0.97 = 1.8915.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime

from src.betting.odds import OddsError, price_ok, worse_price

TOLERANCE = 1e-9  # a rounding wobble this small never turns a 3% edge into "not strong"


def edge(chance: float, price: float) -> float:
    """How much a bet returns on average for each peso staked, beyond the stake: 0.0335 means 3.35%."""
    if not 0 < chance < 1:
        raise OddsError(f"A chance must be between 0 and 1, not {chance}.")
    if not price_ok(price):
        raise OddsError(f"Decimal odds of {price} are outside 1.01 to 50, so they can't be a real price.")
    return chance * price - 1


def is_strong(edge_value: float, min_edge: float) -> bool:
    """A pick is strong only if its edge is at least the threshold (3%)."""
    return edge_value >= min_edge - TOLERANCE


def min_odds(chance: float, min_edge: float) -> float:
    """The exact lowest decimal odds with an edge of min_edge: (1 + 0.03) / chance."""
    if not 0 < chance < 1:
        raise OddsError(f"A chance must be between 0 and 1, not {chance}.")
    return (1 + min_edge) / chance


def shown_min_odds(chance: float, min_edge: float) -> float:
    """The minimum odds rounded up to the next 0.01, the way a book shows prices: 1.9434 shows as 1.95."""
    return math.ceil(min_odds(chance, min_edge) * 100 - TOLERANCE * 100) / 100


def price_to_use(reference: float | None, book: float | None, worse_by: float) -> float | None:
    """My book's price when I've typed it in, else the reference price made worse_by worse, else nothing."""
    if book is not None:
        if not price_ok(book):
            raise OddsError(f"A book price of {book} is outside 1.01 to 50. Check the number and send it again.")
        return float(book)
    if reference is None or not price_ok(reference):
        return None
    return worse_price(reference, worse_by)


@dataclass(frozen=True)
class Offer:
    """One side of one game in one market, as the system sees it at 3 PM Manila."""

    game_id: str
    us_date: date
    market: str  # moneyline (totals in week 10)
    side: str  # home or away (over or under for totals)
    chance: float  # the blended chance for this side
    model_chance: float  # the model's own chance for this side
    market_chance: float  # the market's no-vig chance at 3 PM for this side
    reference_price: float  # the middle bookmaker's decimal odds at 3 PM (2025: the fair price)
    worse_by: float  # money.reference_odds_worse_by
    book_price: float | None = None  # my book's price, once typed in with /odds
    close_chance: float | None = None  # the market's no-vig chance at the close, known later
    first_pitch: datetime | None = None
    starters_known: bool = True
    label: str = ""  # like "Yankees to win", for messages and reports

    @property
    def has_price(self) -> bool:
        try:
            return price_to_use(self.reference_price, self.book_price, self.worse_by) is not None
        except OddsError:
            return False

    @property
    def price(self) -> float:
        found = price_to_use(self.reference_price, self.book_price, self.worse_by)
        if found is None:
            raise OddsError(f"{self.game_id} {self.side} has no usable price.")
        return found

    @property
    def edge(self) -> float:
        return edge(self.chance, self.price)

    def strong(self, min_edge: float) -> bool:
        return is_strong(self.edge, min_edge)

    def min_odds(self, min_edge: float) -> float:
        return shown_min_odds(self.chance, min_edge)

    @property
    def blend_leans_here(self) -> bool:
        """The blend gives this side more than the market does: a better price could make it a pick."""
        return self.chance > self.market_chance + TOLERANCE

    @property
    def clv(self) -> float | None:
        """CLV at this price: price x closing no-vig chance - 1 (success criterion 5); None before the close."""
        return None if self.close_chance is None else self.price * self.close_chance - 1
