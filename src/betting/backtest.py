"""The backtest: each season with odds replayed day by day, as if the system had been live.

For every US date, in order:

    1. the blend's weights: refitted at the start of each month on every earlier game with odds
       (never a later one); with fewer than blend.min_games such games, or a model weight not
       above zero, the blend is the market alone and nothing can be a strong pick yet
    2. both sides of every game with odds become offers: the blended chance, the model's and the
       market's, priced at the reference price made 3% worse (2025: the free set's fair opening
       price stands in for 3 PM)
    3. the shadow leans, then the day's picks, price checks and parlay under the money rules,
       with the bankroll and stop rules as they stood that morning
    4. the real results settle the bets overnight; CLV at the bet's price is price x closing
       no-vig chance - 1

Each season starts again from the starting bankroll. Stop 1 (25% below the start) ends that
season's betting; stop 2 (5 losses in a row) skips the next game day for the self-review.
Nothing here writes to live.db.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

import numpy as np

from src.betting.blend import MARKET_ONLY, BlendError, BlendWeights, Games, fit_blend
from src.betting.edge import Offer
from src.betting.leans import Lean, find_leans
from src.betting.risk import Risk, Settled
from src.betting.rules import DayState, Parlay, plan_day
from src.betting.stakes import single_stake
from src.model.metrics import Range, bootstrap_mean

DASH = "\u2013"  # an en dash, for ranges
EDGE_BUCKETS = ((0.03, 0.05, f"3{DASH}5%"), (0.05, 0.08, f"5{DASH}8%"), (0.08, math.inf, "8% or more"))


@dataclass(frozen=True)
class Bet:
    """One settled bet in the replay: a single pick, a parlay, or a flat baseline bet."""

    us_date: date
    game_id: str  # a parlay: its legs' game IDs joined by +
    kind: str  # single, parlay or baseline
    side: str  # home or away; a parlay: its legs' sides joined by +
    chance: float  # the blended chance (a parlay: the legs' chances multiplied)
    price: float
    stake: int
    won: bool
    close_chance: float | None  # the side's closing no-vig chance (a parlay: multiplied), None without a close
    first_pitch: datetime | None = None

    @property
    def edge(self) -> float:
        return self.chance * self.price - 1

    @property
    def profit(self) -> float:
        return self.stake * (self.price - 1) if self.won else -float(self.stake)

    @property
    def units(self) -> float:
        """Profit for each peso staked: +0.95 is a win at 1.95, -1 a loss."""
        return self.profit / self.stake

    @property
    def clv(self) -> float | None:
        return None if self.close_chance is None else self.price * self.close_chance - 1


@dataclass(frozen=True)
class Refit:
    """The blend used from one day on: fitted on `games` earlier games, or the market alone."""

    from_day: date
    games: int
    weights: BlendWeights
    note: str  # in plain words


@dataclass
class SeasonRun:
    season: int
    worse_by: float
    start: float
    singles: list[Bet] = field(default_factory=list)
    parlays: list[Bet] = field(default_factory=list)
    leans: list[Lean] = field(default_factory=list)
    price_checks: int = 0
    days: list[date] = field(default_factory=list)  # game days with odds
    bankroll: list[float] = field(default_factory=list)  # the bankroll at the end of each game day
    paused_days: int = 0
    refits: list[Refit] = field(default_factory=list)
    events: list[str] = field(default_factory=list)
    biggest_drop: float = 0.0
    longest_streak: int = 0
    stopped_on: date | None = None
    games: int = 0  # games with odds
    games_with_close: int = 0
    baselines: dict[str, list[Bet]] = field(default_factory=dict)

    @property
    def end(self) -> float:
        return self.bankroll[-1] if self.bankroll else self.start


@dataclass(frozen=True)
class Summary:
    """Bets in plain numbers."""

    bets: int
    won: int
    staked: float
    profit: float
    roi: Range  # profit per peso staked, with its likely range
    clv: Range  # CLV at the bet's price, with its range (bets with a close only)

    @property
    def win_rate(self) -> float:
        return self.won / self.bets if self.bets else float("nan")

    @property
    def units(self) -> float:
        return self.profit / (self.staked / self.bets) if self.bets else 0.0


def summarize(bets: Sequence[Bet], level: float = 0.95) -> Summary:
    units = np.array([b.units for b in bets])
    clvs = np.array([b.clv for b in bets if b.clv is not None])
    return Summary(len(bets), sum(b.won for b in bets), float(sum(b.stake for b in bets)),
                   float(sum(b.profit for b in bets)), bootstrap_mean(units, level), bootstrap_mean(clvs, level))


def bucket(edge: float) -> str:
    for low, high, name in EDGE_BUCKETS:
        if low - 1e-9 <= edge < high:
            return name
    return "below 3%"


# ---------------------------------------------------------------- the replay


def month_start(day: date) -> date:
    return day.replace(day=1)


def refit(games: Games, before: date, min_games: int, level: float, home_bonus: bool = True) -> Refit:
    """The blend as it could have been fitted on the first of a month: earlier counted games with odds only."""
    with_odds = games.with_odds()
    earlier = with_odds.take(with_odds.dates < np.datetime64(before))
    count = len(earlier)
    if count < min_games:
        return Refit(before, count, BlendWeights(*MARKET_ONLY),
                     f"market alone: {count:,} earlier games with odds, fewer than {min_games:,}")
    try:
        fit = fit_blend(earlier.y, earlier.market, earlier.model, level, intercept=home_bonus)
    except BlendError as err:
        return Refit(before, count, BlendWeights(*MARKET_ONLY), f"market alone: {err}")
    if fit.weights.model_weight <= 0:
        return Refit(before, count, BlendWeights(*MARKET_ONLY),
                     f"market alone: the model's weight on {count:,} earlier games was {fit.weights.model_weight:+.3f}")
    return Refit(before, count, fit.weights, f"fitted on {count:,} earlier games: {fit.weights.describe()}")


def _when(value: np.datetime64) -> datetime | None:
    if np.isnat(value):
        return None
    return datetime.fromisoformat(str(value.astype("datetime64[s]"))).replace(tzinfo=UTC)


def offers_for(games: Games, rows: np.ndarray, weights: BlendWeights, worse_by: float) -> list[Offer]:
    """Both sides of each game, as the system would have seen them at 3 PM."""
    out = []
    for i in rows:
        day = date.fromisoformat(str(games.dates[i]))
        close = None if np.isnan(games.market_close[i]) else float(games.market_close[i])
        home = float(weights.home_chance(games.market[i], games.model[i]))
        for side, chance, model, market, price, closing in (
            ("home", home, games.model[i], games.market[i], games.home_price[i], close),
            ("away", 1 - home, 1 - games.model[i], 1 - games.market[i], games.away_price[i],
             None if close is None else 1 - close),
        ):
            out.append(Offer(games.game_ids[i], day, "moneyline", side, chance=float(chance),
                             model_chance=float(model), market_chance=float(market), reference_price=float(price),
                             worse_by=worse_by, close_chance=closing, first_pitch=_when(games.first_pitch[i])))
    return out


def _won(offer: Offer, home_won: float) -> bool:
    return bool(home_won) if offer.side == "home" else not bool(home_won)


def replay_season(games: Games, season: int, settings: Any, worse_by: float | None = None) -> SeasonRun:
    """Replay one season day by day. `games` holds every walk-forward game (earlier seasons feed the blend)."""
    money, level = settings.money, settings.success.confidence_level
    worse_by = money.reference_odds_worse_by if worse_by is None else worse_by
    risk = Risk.from_settings(settings)
    run = SeasonRun(season, worse_by, risk.start)
    priced = (games.seasons == season) & ~np.isnan(games.market) & ~np.isnan(games.home_price) \
        & ~np.isnan(games.away_price) & games.counted
    index = {g: i for i, g in enumerate(games.game_ids)}
    rows = np.flatnonzero(priced)
    run.games = len(rows)
    run.games_with_close = int((~np.isnan(games.market_close[rows])).sum())
    by_day: dict[date, list[int]] = {}
    for i in rows:
        by_day.setdefault(date.fromisoformat(str(games.dates[i])), []).append(int(i))
    weights, fitted_for = BlendWeights(*MARKET_ONLY), None
    for day in sorted(by_day):
        if fitted_for != month_start(day):
            fitted_for = month_start(day)
            found = refit(games, fitted_for, settings.blend.min_games, level, settings.blend.home_bonus)
            run.refits.append(Refit(day, found.games, found.weights, found.note))
            weights = found.weights
        offers = offers_for(games, np.array(by_day[day]), weights, worse_by)
        run.leans.extend(find_leans(offers, money.lean_min_gap))
        reviewing = risk.review_needed and not risk.stopped
        plan = plan_day(offers, settings, DayState(bankroll=risk.bankroll, paused=risk.paused))
        run.days.append(day)
        if plan.paused:
            run.paused_days += 1
        run.price_checks += len(plan.price_checks)
        settled: list[Settled] = []
        for pick in plan.picks:
            o = pick.offer
            bet = Bet(day, o.game_id, "single", o.side, o.chance, o.price, pick.stake,
                      _won(o, games.y[index[o.game_id]]), o.close_chance, o.first_pitch)
            run.singles.append(bet)
            settled.append(Settled(day, o.first_pitch, o.game_id, "single", "win" if bet.won else "loss", bet.profit))
        if plan.parlay is not None:
            bet = _parlay_bet(day, plan.parlay, games, index)
            run.parlays.append(bet)
            last = max((leg.first_pitch for leg in plan.parlay.legs if leg.first_pitch), default=None)
            settled.append(Settled(day, last, bet.game_id, "parlay", "win" if bet.won else "loss", bet.profit))
        risk.settle_all(settled)
        if reviewing:
            risk.finish_review()  # the paused day was the self-review
        if risk.stopped and run.stopped_on is None:
            run.stopped_on = day
        run.bankroll.append(risk.bankroll)
    run.events, run.biggest_drop, run.longest_streak = list(risk.events), risk.biggest_drop, risk.longest_streak
    run.baselines = flat_baselines(games, rows, settings, worse_by)
    return run


def _parlay_bet(day: date, parlay: Parlay, games: Games, index: dict[str, int]) -> Bet:
    won = all(_won(leg, games.y[index[leg.game_id]]) for leg in parlay.legs)
    closes = [leg.close_chance for leg in parlay.legs]
    close = None if None in closes else math.prod(c for c in closes if c is not None)
    return Bet(day, "+".join(leg.game_id for leg in parlay.legs), "parlay", "+".join(leg.side for leg in parlay.legs),
               parlay.chance, parlay.price, parlay.stake, won, close)


def flat_baselines(games: Games, rows: np.ndarray, settings: Any, worse_by: float) -> dict[str, list[Bet]]:
    """The fixed stake on every game's home team, and on every game's favorite, at the same prices (no stop rules)."""
    stake = single_stake(settings)
    out: dict[str, list[Bet]] = {"home": [], "favorite": []}
    for i in rows:
        day = date.fromisoformat(str(games.dates[i]))
        close = None if np.isnan(games.market_close[i]) else float(games.market_close[i])
        for name, side in (("home", "home"), ("favorite", "home" if games.market[i] >= 0.5 else "away")):
            home = side == "home"
            out[name].append(Bet(
                day, games.game_ids[i], "baseline", side, float(games.market[i] if home else 1 - games.market[i]),
                round(float(games.home_price[i] if home else games.away_price[i]) * (1 - worse_by), 4), stake,
                bool(games.y[i]) if home else not bool(games.y[i]),
                None if close is None else (close if home else 1 - close)))
    return out


# ---------------------------------------------------------------- what the gate needs from a replay


@dataclass(frozen=True)
class Calibration:
    """Over all games: the model's average chance for the side it favors, against how often that side won."""

    games: int
    predicted: float
    actual: float

    @property
    def gap(self) -> float:
        return abs(self.predicted - self.actual)


def favored_side_calibration(games: Games) -> Calibration:
    favored_home = games.model >= 0.5
    chance = np.where(favored_home, games.model, 1 - games.model)
    won = np.where(favored_home, games.y, 1 - games.y)
    n = len(games)
    return Calibration(n, float(chance.mean()) if n else float("nan"), float(won.mean()) if n else float("nan"))


def lean_clvs(chance: np.ndarray, market: np.ndarray, close: np.ndarray, min_gap: float) -> np.ndarray:
    """The CLV of every lean a set of home-team chances would make: the same rule as find_leans, on arrays."""
    ok = ~np.isnan(chance) & ~np.isnan(market) & ~np.isnan(close)
    home = ok & (chance - market >= min_gap - 1e-9)
    away = ok & ((1 - chance) - (1 - market) >= min_gap - 1e-9)
    return np.concatenate([(close - market)[home], (market - close)[away]])


@dataclass
class Backtest:
    """Every replayed season, plus what-if replays at worse prices."""

    version: str
    runs: dict[int, SeasonRun]
    waiting: list[int]  # development seasons without odds yet
    worse: dict[float, dict[int, SeasonRun]]  # worse_by -> season -> replay, for "if prices were worse"
    calibration: Calibration
    level: float
    lean_comparison: dict[str, Range] = field(default_factory=dict)  # "model" and each baseline -> lean CLV

    @property
    def singles(self) -> list[Bet]:
        return [b for r in self.runs.values() for b in r.singles]

    @property
    def parlays(self) -> list[Bet]:
        return [b for r in self.runs.values() for b in r.parlays]

    @property
    def leans(self) -> list[Lean]:
        return [x for r in self.runs.values() for x in r.leans]


def run_backtest(games: Games, seasons: Sequence[int], settings: Any, version: str,
                 what_if: Sequence[float] = (0.04, 0.05)) -> Backtest:
    """Replay every development season in `seasons` that has odds; list the ones still waiting for odds."""
    with_odds = {int(s) for s in games.seasons[~np.isnan(games.market) & games.counted]}
    replayable = [s for s in seasons if s in with_odds]
    waiting = [s for s in seasons if s not in with_odds]
    runs = {s: replay_season(games, s, settings) for s in replayable}
    worse = {w: {s: replay_season(games, s, settings, w) for s in replayable} for w in what_if
             if w != settings.money.reference_odds_worse_by}
    counted = games.take(np.isin(games.seasons, replayable) & games.counted)
    level, gap = settings.success.confidence_level, settings.money.lean_min_gap
    comparison = {name: bootstrap_mean(lean_clvs(chance, counted.market, counted.market_close, gap), level)
                  for name, chance in {"model": counted.model, **counted.baselines}.items()}
    return Backtest(version, runs, waiting, worse, favored_side_calibration(counted), level, comparison)
