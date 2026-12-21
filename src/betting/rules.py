"""The day's picks, price checks and parlay, under the Brief's money rules.

    1. No picks at all while the system is paused (a stop rule fired).
    2. A side can be picked only if both starting pitchers are known, the health check let its
       market through and it has a price; only the better side of each game and market counts.
    3. Strong picks: edge at least 3%, best edges first (ties by first pitch, then game ID);
       at most 3 a day, at most 2 on one game, and only while the day's stakes stay within 6%
       of the bankroll.
    4. Price checks: the 3 sides with the biggest edges that aren't picks but where the blend
       leans their way (its chance above the market's), each with the lowest odds worth taking.
       If my book's price clears that, my /odds reply makes it a strong pick (Phase 7).
    5. The parlay: on a day with strong picks from 2 or more games, one parlay of the best pick
       of each game, priced at the legs' prices multiplied, with its own 1% stake inside the
       daily cap. It's tracked separately from the singles.

"No picks today" is a good result.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from src.betting.edge import Offer, is_strong
from src.betting.stakes import daily_cap, parlay_stake, single_stake

LATEST = datetime(2100, 1, 1, tzinfo=UTC)  # sorts a game with no known first pitch last


@dataclass(frozen=True)
class DayState:
    """What the rules need to know besides the offers."""

    bankroll: float  # the current bankroll, PHP
    paused: str | None = None  # why picks are paused, like "the bankroll is 25% below its start"; None when not
    blocked: Mapping[str, str] = field(default_factory=dict)  # market -> why the health check turned it off


@dataclass(frozen=True)
class Pick:
    offer: Offer
    stake: int


@dataclass(frozen=True)
class PriceCheck:
    offer: Offer
    min_odds: float  # the lowest two-decimal price that makes it a strong pick


@dataclass(frozen=True)
class Parlay:
    legs: tuple[Offer, ...]
    stake: int

    @property
    def price(self) -> float:
        return math.prod(leg.price for leg in self.legs)

    @property
    def chance(self) -> float:
        """Every leg must win; the legs are different games, so their chances multiply."""
        return math.prod(leg.chance for leg in self.legs)

    @property
    def edge(self) -> float:
        return self.chance * self.price - 1


@dataclass
class DayPlan:
    picks: list[Pick] = field(default_factory=list)
    price_checks: list[PriceCheck] = field(default_factory=list)
    parlay: Parlay | None = None
    skipped: list[tuple[Offer, str]] = field(default_factory=list)  # strong sides left out, and why
    paused: str | None = None

    @property
    def staked(self) -> int:
        return sum(p.stake for p in self.picks) + (self.parlay.stake if self.parlay else 0)


def _order(offer: Offer) -> tuple[float, datetime, str, str, str]:
    return (-offer.edge, offer.first_pitch or LATEST, offer.game_id, offer.market, offer.side)


def usable(offers: Sequence[Offer], state: DayState) -> tuple[list[Offer], list[tuple[Offer, str]]]:
    """The better side of each game and market among the sides that may be picked, and the ones left out."""
    left_out: list[tuple[Offer, str]] = []
    best: dict[tuple[str, str], Offer] = {}
    for offer in offers:
        if offer.market in state.blocked:
            left_out.append((offer, f"the health check turned {offer.market} off: {state.blocked[offer.market]}"))
            continue
        if not offer.starters_known:
            left_out.append((offer, "a starting pitcher isn't known yet"))
            continue
        if not offer.has_price:
            left_out.append((offer, "no price"))
            continue
        key = (offer.game_id, offer.market)
        if key not in best or _order(offer) < _order(best[key]):
            best[key] = offer
    return sorted(best.values(), key=_order), left_out


def plan_day(offers: Sequence[Offer], settings: object, state: DayState) -> DayPlan:
    """Choose the day's strong picks, price checks and parlay."""
    money = settings.money  # type: ignore[attr-defined]
    if state.paused:
        return DayPlan(paused=state.paused)
    candidates, left_out = usable(offers, state)
    plan = DayPlan()
    plan.skipped.extend((o, why) for o, why in left_out if o.has_price and is_strong(o.edge, money.min_edge))
    cap = daily_cap(settings, state.bankroll)
    stake = single_stake(settings)
    per_game: dict[str, int] = {}
    strong = [o for o in candidates if o.strong(money.min_edge)]
    for offer in strong:
        if len(plan.picks) >= money.max_picks_per_day:
            plan.skipped.append((offer, f"the day already has {money.max_picks_per_day} strong picks"))
        elif per_game.get(offer.game_id, 0) >= money.max_picks_per_game:
            plan.skipped.append((offer, f"this game already has {money.max_picks_per_game} picks"))
        elif plan.staked + stake > cap + 1e-9:
            plan.skipped.append((offer, f"the day's stakes would pass {money.max_daily_stake_share:.0%} of the "
                                        "bankroll"))
        else:
            plan.picks.append(Pick(offer, stake))
            per_game[offer.game_id] = per_game.get(offer.game_id, 0) + 1
    checks = [o for o in candidates if not o.strong(money.min_edge) and o.blend_leans_here]
    plan.price_checks = [PriceCheck(o, o.min_odds(money.min_edge)) for o in checks[:money.price_checks_per_day]]
    plan.parlay = _parlay(plan, settings, cap)
    return plan


def _parlay(plan: DayPlan, settings: object, cap: float) -> Parlay | None:
    rules = settings.money.parlay  # type: ignore[attr-defined]
    if not rules.enabled or rules.max_per_day < 1:
        return None
    legs: dict[str, Offer] = {}
    for pick in plan.picks:  # picks are in edge order, so the first of each game is its best
        legs.setdefault(pick.offer.game_id, pick.offer)
    if len(legs) < rules.min_legs:
        return None
    stake = parlay_stake(settings)
    if plan.staked + stake > cap + 1e-9:
        return None
    return Parlay(tuple(legs.values()), stake)
