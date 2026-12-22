"""The blend: the market's chance and the model's, combined into the chance we bet on.

    blended chance (home team) = logistic(intercept + market weight x logit(market's no-vig chance at 3 PM)
                                          + model weight x logit(model's chance))

and the away team's blended chance is 1 minus that. The three numbers come from a logistic
regression fitted on past games with odds (every development season with odds: 2025 until
the paid month), and live in config/settings.toml under [blend], refitted only between
seasons. The fit also answers success criterion 3: is the model's weight above zero, with
its 95% range above zero? A weight of zero means the model knows nothing the market doesn't,
and the blend is just the market.

The intercept is a bonus for every home team on top of the market's price. Since Dec 22 the
blend for picks is fitted without one (setting blend.home_bonus = false): fitted on 2025
alone, it made nearly every pick a home team, and its range included zero (docs/decisions.md).
Criterion 3's test keeps its intercept, so its numbers are the same either way.

The model's chances come from the walk-forward file of its saved version
(models/<version>/walk_forward.csv), so every chance was made without seeing its season.
The market's chances are read fresh from the odds table (src/betting/jobs.py), so the paid
month's seasons can join the fit without retraining the model.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

import numpy as np
from scipy.stats import norm

from src.data.errors import DataError
from src.model.calibrate import logistic, logit
from src.model.metrics import log_loss

FIT_STEPS = 50  # Newton's method settles in under 10 steps on these fits
MIN_FIT_GAMES = 30  # below this the fit's math is meaningless; settings ask for far more (blend.min_games)
MARKET_ONLY = (0.0, 1.0, 0.0)


class BlendError(DataError):
    """The blend can't be fitted or used. The message says why and what to do."""


@dataclass(frozen=True)
class BlendWeights:
    intercept: float = 0.0
    market_weight: float = 1.0
    model_weight: float = 0.0

    @classmethod
    def from_settings(cls, settings: Any) -> BlendWeights:
        b = settings.blend
        intercept = float(b.intercept) if b.home_bonus else 0.0  # no home bonus: the intercept is never used
        return cls(intercept, float(b.market_weight), float(b.model_weight))

    @property
    def market_only(self) -> bool:
        return (self.intercept, self.market_weight, self.model_weight) == MARKET_ONLY

    def home_chance(self, market: np.ndarray | float, model: np.ndarray | float) -> np.ndarray:
        """The home team's blended chance, from the market's and the model's chances for the home team."""
        return logistic(self.intercept + self.market_weight * logit(market) + self.model_weight * logit(model))

    def chance(self, side: str, market_home: np.ndarray | float, model_home: np.ndarray | float) -> np.ndarray:
        """A side's blended chance; the away side gets 1 minus the home side's, so the two always add up to 1."""
        home = self.home_chance(market_home, model_home)
        return home if side == "home" else 1 - home

    def describe(self) -> str:
        return (f"intercept {self.intercept:+.3f}, market weight {self.market_weight:.3f}, "
                f"model weight {self.model_weight:+.3f}")


@dataclass(frozen=True)
class Fit:
    """One fitted blend, with a range for each weight."""

    weights: BlendWeights
    games: int
    level: float
    errors: tuple[float, float, float]  # standard errors: intercept, market weight, model weight

    def range(self, which: int) -> tuple[float, float]:
        z = float(norm.ppf(0.5 + self.level / 2))
        value = (self.weights.intercept, self.weights.market_weight, self.weights.model_weight)[which]
        return value - z * self.errors[which], value + z * self.errors[which]

    @property
    def model_range(self) -> tuple[float, float]:
        return self.range(2)

    @property
    def verdict(self) -> str:
        """above zero, below zero, or can't tell, for the model's weight."""
        low, high = self.model_range
        return "above zero" if low > 0 else ("below zero" if high < 0 else "can't tell")


def fit_blend(y: np.ndarray, market: np.ndarray, model: np.ndarray, level: float = 0.95,
              intercept: bool = True) -> Fit:
    """Fit outcome ~ logit(market) + logit(model) by maximum likelihood (Newton's method), with standard errors.

    The errors come from the curvature of the fit at its best point (the usual logistic
    regression errors), so the 95% range is weight +/- 1.96 errors. With intercept=False the
    intercept is fixed at 0 (no home bonus), and its error is 0.
    """
    y = np.asarray(y, dtype=float)
    if len(y) < MIN_FIT_GAMES or len(np.unique(y)) < 2:
        raise BlendError(f"Only {len(y)} games with odds and a result: too few to fit the blend.")
    columns = [np.ones(len(y))] if intercept else []
    x = np.column_stack([*columns, logit(market), logit(model)])
    beta = np.array(MARKET_ONLY if intercept else MARKET_ONLY[1:])  # start from "the market alone"
    try:
        for _ in range(FIT_STEPS):
            p = logistic(x @ beta)
            step = np.linalg.solve(x.T @ (x * (p * (1 - p))[:, None]), x.T @ (y - p))
            beta = beta + step
            if np.max(np.abs(step)) < 1e-10:
                break
        p = logistic(x @ beta)
        covariance = np.linalg.inv(x.T @ (x * (p * (1 - p))[:, None]))
    except np.linalg.LinAlgError as err:
        raise BlendError("The blend can't be fitted: the market's and the model's chances move exactly together "
                         "on these games.") from err
    if not np.all(np.isfinite(beta)) or not np.all(np.isfinite(covariance)):
        raise BlendError("The blend's fit didn't settle on these games; look at the odds for a broken source.")
    errors = np.sqrt(np.maximum(np.diag(covariance), 0.0))
    if not intercept:  # the intercept was fixed at 0, not fitted
        beta, errors = np.concatenate([[0.0], beta]), np.concatenate([[0.0], errors])
    return Fit(BlendWeights(*map(float, beta)), len(y), level, (float(errors[0]), float(errors[1]),
                                                                 float(errors[2])))


# ---------------------------------------------------------------- the games the blend and the backtest use


@dataclass
class Games:
    """Past games with the model's walk-forward chance and, where stored, the market's (all for the home team)."""

    game_ids: list[str]
    seasons: np.ndarray
    dates: np.ndarray  # datetime64[D], the US date
    y: np.ndarray  # 1 when the home team won
    model: np.ndarray  # the model's walk-forward chance
    counted: np.ndarray  # a development season (2020 is shown, not counted)
    market: np.ndarray  # the market's no-vig chance at 3 PM; NaN where there are no odds
    market_close: np.ndarray  # the market's no-vig chance at the close; NaN where there is none
    home_price: np.ndarray  # the reference decimal price at 3 PM for each side; NaN where there is none
    away_price: np.ndarray
    first_pitch: np.ndarray  # datetime64[s] in UTC; NaT when not known
    baselines: dict[str, np.ndarray] = field(default_factory=dict)  # name -> walk-forward chance, for comparison

    def take(self, mask: np.ndarray) -> Games:
        mask = np.asarray(mask, dtype=bool)
        parts: dict[str, Any] = {}
        for f in fields(self):
            value = getattr(self, f.name)
            if isinstance(value, list):
                parts[f.name] = [v for v, keep in zip(value, mask, strict=True) if keep]
            elif isinstance(value, dict):
                parts[f.name] = {name: column[mask] for name, column in value.items()}
            else:
                parts[f.name] = value[mask]
        return Games(**parts)

    def with_odds(self) -> Games:
        """Counted games with the market's 3 PM chance: the ones the blend is fitted on."""
        return self.take(~np.isnan(self.market) & self.counted)

    def order(self) -> np.ndarray:
        """Game positions in the order they were played: date, first pitch, then game ID."""
        pitch = np.where(np.isnat(self.first_pitch), np.datetime64("2100-01-01T00:00:00"), self.first_pitch)
        return np.array(sorted(range(len(self)), key=lambda i: (self.dates[i], pitch[i], self.game_ids[i])),
                        dtype=int)

    def __len__(self) -> int:
        return len(self.game_ids)


def concat(*parts: Games) -> Games:
    """Several sets of games as one, in the order given; a baseline missing from a part is empty there."""
    names = sorted({name for g in parts for name in g.baselines})
    out: dict[str, Any] = {}
    for f in fields(Games):
        if f.name == "baselines":
            out[f.name] = {n: np.concatenate([g.baselines.get(n, np.full(len(g), np.nan)) for g in parts])
                           for n in names}
        elif f.name == "game_ids":
            out[f.name] = [game for g in parts for game in g.game_ids]
        else:
            out[f.name] = np.concatenate([getattr(g, f.name) for g in parts])
    return Games(**out)


def empty_like(n: int, dtype: str = "float") -> np.ndarray:
    return np.full(n, np.nan) if dtype == "float" else np.full(n, np.datetime64("NaT", "s"), dtype="datetime64[s]")


BASELINES = ("elo_sp", "pythagorean", "home")  # walk-forward baselines kept for comparing leans


def read_walk_forward(path: Path, learner: str) -> Games:
    """The walk-forward file of a saved model: its own (calibrated) chance for every game, without the market,
    plus the baselines' chances where the file has them."""
    if not path.exists():
        raise BlendError(f"{path} is missing. Train a model first with python manage.py train.")
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if not rows or learner not in rows[0]:
        raise BlendError(f"{path} has no {learner} column. Train a model again with python manage.py train.")
    n = len(rows)
    return Games(
        game_ids=[r["game_id"] for r in rows],
        seasons=np.array([int(r["season"]) for r in rows]),
        dates=np.array([r["us_date"] for r in rows], dtype="datetime64[D]"),
        y=np.array([float(r["home_win"]) for r in rows]),
        model=np.array([float(r[learner]) for r in rows]),
        counted=np.array([r["counted"] == "1" for r in rows]),
        market=empty_like(n), market_close=empty_like(n), home_price=empty_like(n), away_price=empty_like(n),
        first_pitch=empty_like(n, "time"),
        baselines={name: np.array([float(r[name]) if r[name] else np.nan for r in rows])
                   for name in BASELINES if name in rows[0] and name != learner},
    )


def attach_odds(games: Games, market: dict[str, float], market_close: dict[str, float],
                prices: dict[str, dict[str, float]], first_pitch: dict[str, Any] | None = None) -> Games:
    """The same games with the stored market chances, reference prices and first-pitch times filled in."""
    first_pitch = first_pitch or {}

    def column(values: dict[str, float]) -> np.ndarray:
        return np.array([values.get(g, np.nan) for g in games.game_ids], dtype=float)

    pitch = np.array([np.datetime64(first_pitch[g].replace(tzinfo=None), "s") if first_pitch.get(g) is not None
                      else np.datetime64("NaT", "s") for g in games.game_ids], dtype="datetime64[s]")
    return Games(games.game_ids, games.seasons, games.dates, games.y, games.model, games.counted,
                 column(market), column(market_close),
                 column({g: p["home"] for g, p in prices.items() if "home" in p}),
                 column({g: p["away"] for g, p in prices.items() if "away" in p}), pitch, games.baselines)


# ---------------------------------------------------------------- success criterion 3


@dataclass
class BlendResult:
    pooled: Fit  # the blend for picks: with an intercept only when blend.home_bonus is true
    seasons: dict[int, Fit]  # criterion 3, season by season (always with an intercept)
    games: Games  # the games with odds it was fitted on
    level: float
    min_games: int
    test: Fit | None = None  # criterion 3 on every season together, with an intercept; None: the same as pooled

    @property
    def criterion_fit(self) -> Fit:
        """The fit criterion 3's numbers come from: always with an intercept."""
        return self.test if self.test is not None else self.pooled

    @property
    def home_bonus(self) -> bool:
        return self.test is None

    @property
    def criterion3(self) -> str:
        """met, not met, or can't tell (the paper test decides)."""
        verdicts = [f.verdict for f in self.seasons.values()]
        if verdicts and all(v == "above zero" for v in verdicts):
            return "met"
        if any(v == "below zero" for v in verdicts):
            return "not met"
        return "can't tell"

    @property
    def usable(self) -> bool:
        """Whether the pooled fit may become the settings: enough games, and a model weight above zero."""
        return self.pooled.games >= self.min_games and self.pooled.weights.model_weight > 0

    @property
    def settings_weights(self) -> BlendWeights:
        """What the [blend] settings should hold: the pooled fit when usable, else the market alone."""
        return self.pooled.weights if self.usable else BlendWeights(*MARKET_ONLY)

    def log_losses(self) -> dict[str, float]:
        g = self.games
        losses = {"market": log_loss(g.y, g.market), "model": log_loss(g.y, g.model),
                  "blend": log_loss(g.y, self.pooled.weights.home_chance(g.market, g.model))}
        if self.test is not None:
            losses["with_bonus"] = log_loss(g.y, self.test.weights.home_chance(g.market, g.model))
        return losses


def blend_result(games: Games, level: float, min_games: int, home_bonus: bool = True) -> BlendResult:
    """Criterion 3 season by season, and the blend for picks (with a home bonus only if `home_bonus`)."""
    with_odds = games.with_odds()
    if not len(with_odds):
        raise BlendError("No development season has odds yet, so the blend can't be fitted. The free 2025 set "
                         "comes with python manage.py backfill-extra.")
    seasons = {}
    for season in sorted(set(with_odds.seasons.tolist())):
        one = with_odds.take(with_odds.seasons == season)
        seasons[int(season)] = fit_blend(one.y, one.market, one.model, level)
    test = fit_blend(with_odds.y, with_odds.market, with_odds.model, level)
    if home_bonus:
        return BlendResult(test, seasons, with_odds, level, min_games)
    pooled = fit_blend(with_odds.y, with_odds.market, with_odds.model, level, intercept=False)
    return BlendResult(pooled, seasons, with_odds, level, min_games, test=test)


def render(result: BlendResult, version: str, when: str) -> str:
    """The blend report, in plain words."""
    p = result.pooled  # the blend for picks
    c = result.criterion_fit  # criterion 3's fit, with an intercept
    low, high = c.model_range
    losses = result.log_losses()
    seasons = ", ".join(map(str, result.seasons))
    pct = round(result.level * 100)
    verdict = {
        "met": "**Success criterion 3 is met**: in every season with odds, the model's weight is above zero with "
               f"its whole {pct}% range above zero. The model adds something the market doesn't know.",
        "not met": "**Success criterion 3 is not met**: in at least one season the model's weight is below zero with "
                   f"its whole {pct}% range below zero. Leaning on the model there would have hurt.",
        "can't tell": f"**Success criterion 3 can't tell yet**: the model's {pct}% range includes zero, so these "
                      "games can't show whether the model adds anything to the market. As the Brief says, the "
                      "paper test decides (its shadow leans and their CLV).",
    }[result.criterion3]
    s = result.settings_weights
    if result.usable:
        settings_note = ("These weights become the daily picks' blend with `python manage.py blend --save`, which "
                         "writes them into `config/settings.toml`.")
    elif p.games < result.min_games:
        settings_note = (f"Only {p.games:,} games with odds, fewer than the {result.min_games:,} the settings ask for "
                         "(`blend.min_games`), so the settings stay market-only and no pick can be strong yet.")
    else:
        settings_note = ("The model's weight isn't above zero, so the settings stay market-only: betting against the "
                         "model isn't what the blend is for, and no pick can be strong.")
    lines = [
        f"# Blend report: model {version}", "",
        f"Made {when}. Fitted on {p.games:,} games with odds ({seasons}), each with the model's walk-forward chance "
        "(made without seeing its season) and the market's no-vig chance at 3 PM (in 2025, the free set's opening "
        "consensus stands in for 3 PM).", "",
        "## In plain words", "",
        "The blend weighs the market's opinion and the model's. In success criterion 3's test, the model's weight "
        f"is **{c.weights.model_weight:+.3f}**, with a {pct}% range of {low:+.3f} to {high:+.3f}, and the market's "
        f"weight is {c.weights.market_weight:.3f}. A model weight of 0 would mean the blend is just the market; a "
        "market weight of 1 with a model weight of 0 is the market exactly.", "",
        verdict, "",
        *_fitted_blend(result, pct),
        "## By season (success criterion 3)", "",
        f"| Season | Games with odds | Model weight | {pct}% range | Verdict |", "|---|---|---|---|---|",
        *[f"| {season} | {f.games:,} | {f.weights.model_weight:+.3f} | {f.model_range[0]:+.3f} to "
          f"{f.model_range[1]:+.3f} | {f.verdict} |" for season, f in result.seasons.items()], "",
        "## Log loss on these games", "",
        "Lower is better; always saying 50% scores 0.693.", "",
        "| Chance | Log loss |", "|---|---|",
        f"| The market alone | {losses['market']:.4f} |",
        f"| The model alone | {losses['model']:.4f} |",
        f"| The blend | {losses['blend']:.4f} |",
        *([f"| The blend with a home bonus (not used) | {losses['with_bonus']:.4f} |"] if "with_bonus" in losses
          else []), "",
        "The blend's number is measured on the same games it was fitted on, so it flatters the blend a little. "
        "The backtest avoids that: each month there uses weights fitted only on earlier games.", "",
        "## The settings", "",
        settings_note, "",
        "```toml", "[blend]", f"intercept = {s.intercept:.4f}", f"market_weight = {s.market_weight:.4f}",
        f"model_weight = {s.model_weight:.4f}", "```", "",
    ]
    return "\n".join(lines)


def _fitted_blend(result: BlendResult, pct: int) -> list[str]:
    """The report's section on the blend for picks: its formula and numbers, with or without a home bonus."""
    p = result.pooled
    w = p.weights
    rows = [f"| Market weight | {w.market_weight:.3f} | {p.range(1)[0]:.3f} to {p.range(1)[1]:.3f} |",
            f"| Model weight | {w.model_weight:+.3f} | {p.model_range[0]:+.3f} to {p.model_range[1]:+.3f} |"]
    if result.home_bonus:
        return ["## The fitted blend", "",
                "blended chance (home team) = logistic(intercept + market weight x logit(market's chance) + model "
                "weight x logit(model's chance)), and the away team gets 1 minus it.", "",
                f"| | Value | {pct}% range |", "|---|---|---|",
                f"| Intercept (a home bonus) | {w.intercept:+.3f} | {p.range(0)[0]:+.3f} to {p.range(0)[1]:+.3f} |",
                *rows, ""]
    c = result.criterion_fit
    return ["## The fitted blend, with no home bonus", "",
            "blended chance (home team) = logistic(market weight x logit(market's chance) + model weight x "
            "logit(model's chance)), and the away team gets 1 minus it.", "",
            "The intercept, a bonus for every home team on top of the market's price, is fixed at 0 (setting "
            "`blend.home_bonus = false`, docs/decisions.md). Fitted on these games it would be "
            f"{c.weights.intercept:+.3f}, with a {pct}% range of {c.range(0)[0]:+.3f} to {c.range(0)[1]:+.3f}.", "",
            f"| | Value | {pct}% range |", "|---|---|---|",
            "| Intercept (a home bonus) | 0, fixed | not fitted |", *rows, ""]


def save_weights(settings_path: Path, weights: BlendWeights) -> None:
    """Write the three [blend] numbers into config/settings.toml, keeping every comment as it was."""
    text = settings_path.read_text(encoding="utf-8")
    start = text.find("\n[blend]")
    if start == -1:
        raise BlendError("config/settings.toml has no [blend] section. Get it back with git checkout.")
    end = text.find("\n[", start + 1)
    end = end if end != -1 else len(text)
    section = text[start:end]
    for key, value in (("intercept", weights.intercept), ("market_weight", weights.market_weight),
                       ("model_weight", weights.model_weight)):
        pattern = re.compile(rf"^({key}[ \t]*=[ \t]*)([-+0-9.eE]+)([ \t]*)", flags=re.M)
        found = pattern.search(section)
        if found is None:
            raise BlendError(f"config/settings.toml's [blend] section has no {key} line.")
        new_value = f"{value:.4f}"
        width = len(found.group(2)) + len(found.group(3))  # keep the comments lined up where they fit
        padded = new_value.ljust(width) if found.group(3) and width > len(new_value) else new_value + found.group(3)
        section = section[:found.start(2)] + padded + section[found.end(3):]
    settings_path.write_text(text[:start] + section + text[end:], encoding="utf-8")
