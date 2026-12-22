"""Chances and reasons for stored games from a saved model, and the log of what was predicted.

    python manage.py predict --date 2025-07-04

shows one day's chances from the live model (or, before any model is live, the newest
candidate), with the reasons for each side. The final-exam season (2026) stays locked
until the final exam has run. Phase 6's daily job uses the same functions, then logs each
3 PM chance in live.db (table predictions), which later judges any challenger.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import numpy as np
from sqlalchemy import Engine, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from src.data.tables import Game
from src.db import ModelPrediction
from src.features.build import Names, feature_version, make_groups
from src.features.timeline import GameInfo, GameResult, Lookups, walk
from src.model.dataset import MONEYLINE, Dataset, NoFeaturesError, load_dataset, market_columns
from src.model.explain import GameNames, reasons, row_values
from src.model.registry import Entry, Registry, RegistryError, SavedModel, load_model

SIDES = ("away", "home")


@dataclass
class GamePrediction:
    game_id: str
    us_date: date
    away_team_id: int
    home_team_id: int
    home_chance: float
    version: str
    names: GameNames
    reasons: dict[str, list[str]] = field(default_factory=dict)  # side -> 2 or 3 sentences

    def chance(self, side: str) -> float:
        return self.home_chance if side == "home" else 1 - self.home_chance


def choose(registry: Registry, version: str | None = None, market: str = MONEYLINE) -> Entry:
    """The model asked for, else the live one, else the newest candidate."""
    if version:
        return registry.get(version)
    entry = registry.live(market) or registry.latest(market)
    if entry is None:
        raise RegistryError("No saved model yet. Train one with python manage.py train.")
    return entry


def check_features(entry: Entry, data: Dataset) -> None:
    if data.feature_version != entry.feature_version:
        raise RegistryError(
            f"The features changed since {entry.version} was trained (it learned from feature version "
            f"{entry.feature_version}; the table now holds {data.feature_version}). Train a new model with "
            "python manage.py train.")


def game_names(engine: Engine, data: Dataset) -> dict[str, GameNames]:
    """Team and starter names for each game, for the reasons."""
    names = Names.load(engine)
    with Session(engine) as session:
        games = {g.game_id: g for g in session.scalars(select(Game).where(Game.game_id.in_(data.game_ids)))}
    out = {}
    for game_id, season in zip(data.game_ids, data.seasons.tolist(), strict=True):
        game = games.get(game_id)
        if game is None:
            continue
        teams = {"away": names.team_names.get((season, game.away_team_id), str(game.away_team_id)),
                 "home": names.team_names.get((season, game.home_team_id), str(game.home_team_id))}
        out[game_id] = GameNames(teams, {"away": names.player(game.away_starter_id),
                                         "home": names.player(game.home_starter_id)})
    return out


def predict_data(saved: SavedModel, data: Dataset, names: dict[str, GameNames]) -> list[GamePrediction]:
    check_features(saved.entry, data)
    chances = saved.chances(data)
    pushes = saved.contributions(data)
    out = []
    for i, game_id in enumerate(data.game_ids):
        who = names.get(game_id) or GameNames({"away": "the away team", "home": "the home team"},
                                              {"away": "the away starter", "home": "the home starter"})
        values = row_values(data.columns, data.X[i])
        out.append(GamePrediction(
            game_id, data.dates[i].astype(object), int(data.away_team[i]), int(data.home_team[i]),
            float(chances[i]), saved.entry.version, who,
            {side: reasons(pushes[i], saved.inputs, values, side, who) for side in SIDES}))
    return out


def day_data(engine: Engine, settings: object, day: date, final_done: bool) -> Dataset:
    """The stored features of one US date, played or not."""
    season = load_dataset(engine, settings, [day.year], final=final_done, results_only=False)
    return season.take(season.dates == np.datetime64(day))


def predict_day(engine: Engine, settings: object, registry: Registry, day: date,
                version: str | None = None) -> tuple[Entry, list[GamePrediction]]:
    entry = choose(registry, version)
    try:
        data = day_data(engine, settings, day, registry.final_exam_done(entry.market))
    except NoFeaturesError:
        return entry, []
    if not len(data):
        return entry, []
    saved = load_model(registry, entry)
    return entry, predict_data(saved, data, game_names(engine, data))


def render(day: date, entry: Entry, predictions: Sequence[GamePrediction]) -> str:
    """One day's chances, readable on a laptop screen."""
    lines = [f"Model {entry.version} ({entry.status}, {entry.learner}) for {day:%a %d %b %Y}",
             "Chances made as of 3:00 PM Manila (07:00 UTC) that day, before the market comes in (Phase 5's blend).",
             ""]
    if not predictions:
        lines.append("No stored games on this date.")
        return "\n".join(lines)
    for p in predictions:
        side = "home" if p.home_chance >= 0.5 else "away"
        lines.append(f"{p.game_id}: {p.names.teams['away']} {p.chance('away'):.1%}  at  "
                     f"{p.names.teams['home']} {p.chance('home'):.1%}")
        lines.append(f"  Why {p.names.teams[side]}:")
        lines += [f"    - {text}" for text in p.reasons[side]] or ["    - (no single feature stands out)"]
    return "\n".join(lines)


def log_predictions(engine: Engine, predictions: Sequence[GamePrediction], market: str, kind: str,
                    made_at: datetime) -> int:
    """Store each chance once per game, model and kind; a repeat run leaves the first record as it was."""
    rows = [{"game_id": p.game_id, "us_date": p.us_date, "market": market, "model_version": p.version,
             "home_chance": p.home_chance, "kind": kind, "made_at": made_at,
             "reasons": json.dumps(p.reasons)} for p in predictions]
    if not rows:
        return 0
    with engine.begin() as connection:
        result = connection.execute(insert(ModelPrediction).on_conflict_do_nothing(), rows)
    return int(result.rowcount or 0)


def logged_chances(engine: Engine, version: str, market: str = MONEYLINE, kind: str = "3pm") -> dict[str, float]:
    with Session(engine) as session:
        rows = session.execute(select(ModelPrediction.game_id, ModelPrediction.home_chance).where(
            ModelPrediction.model_version == version, ModelPrediction.market == market, ModelPrediction.kind == kind))
        return {game_id: chance for game_id, chance in rows}


# ---------------------------------------------------------------- live games (Phase 6)


@dataclass
class LivePredictions:
    """Today's chances from the frozen model, with exactly the features they were made from."""

    entry: Entry
    feature_version: str
    predictions: dict[str, GamePrediction]  # by game ID
    features: dict[str, dict[str, float | None]]  # by game ID: every feature the model's market uses


def live_dataset(games: Sequence[GameInfo], values: dict[str, dict[str, float | None]], columns: list[str],
                 version: str) -> Dataset:
    """Games that haven't been played yet as the model's number table (results unknown)."""
    n = len(games)
    nan = np.full(n, np.nan)
    return Dataset(
        columns=list(columns), game_ids=[g.game_id for g in games],
        seasons=np.array([g.season for g in games], dtype=int),
        dates=np.array([g.us_date for g in games], dtype="datetime64[D]"),
        away_team=np.array([g.away_team_id for g in games], dtype=int),
        home_team=np.array([g.home_team_id for g in games], dtype=int),
        X=np.array([[np.nan if values[g.game_id].get(c) is None else values[g.game_id][c] for c in columns]
                    for g in games], dtype=float).reshape(n, len(columns)),
        home_win=nan.copy(), away_runs=nan.copy(), home_runs=nan.copy(),
        scheduled_innings=np.array([g.scheduled_innings for g in games], dtype=int), feature_version=version)


def predict_games(settings: Any, results: Sequence[GameResult], lookups: Lookups, registry: Registry, entry: Entry,
                  games: Sequence[GameInfo], names: dict[str, GameNames]) -> LivePredictions:
    """Chances for games of one US date that haven't started, from only the games finished on earlier dates.

    The same feature walk as training (src/features/timeline.py), so a live game's numbers are made
    exactly as a past game's were. games carry the probable starters.
    """
    if not games:
        return LivePredictions(entry, feature_version(settings), {}, {})
    day = games[0].us_date
    if any(g.us_date != day for g in games):
        raise ValueError("predict_games works on one US date at a time")
    known = [r for r in results if r.known_on < day]  # nothing from the same date, nothing later
    walked = {g.game_id: v for g, v in walk(known, games, make_groups(settings, lookups))}
    columns = market_columns(entry.market)
    version = feature_version(settings)
    data = live_dataset(games, walked, columns, version)
    saved = load_model(registry, entry)
    found = predict_data(saved, data, names)
    features = {g.game_id: {c: _plain_number(walked[g.game_id].get(c)) for c in columns} for g in games}
    return LivePredictions(entry, version, {p.game_id: p for p in found}, features)


def _plain_number(value: Any) -> float | None:
    """A feature value for a snapshot: None stays None, numbers keep 6 significant digits."""
    if value is None:
        return None
    number = float(value)
    return None if number != number else float(f"{number:.6g}")
