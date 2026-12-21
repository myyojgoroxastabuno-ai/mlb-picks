"""Made-up games for the model tests: a Dataset with every moneyline column, and a features table.

The home team's true chance follows a few of the columns (Elo, the starters' game scores,
the bullpens), plus noise, so a model has something real to learn and a baseline has
something to miss.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import numpy as np
from sqlalchemy import Engine, insert

from src.features.build import FEATURE_COLUMNS, FEATURES_METADATA, features_table
from src.model.calibrate import logistic, logit
from src.model.dataset import MONEYLINE, Dataset, market_columns


def true_home_chance(x: np.ndarray, columns: list[str]) -> np.ndarray:
    """The made-up truth: Elo's chance, nudged by the starters and the bullpens."""
    col = {name: x[:, i] for i, name in enumerate(columns)}
    starters = (np.nan_to_num(col["home_sp_game_score"], nan=50) - np.nan_to_num(col["away_sp_game_score"], nan=50))
    bullpens = col["away_bp_fip_30d"] - col["home_bp_fip_30d"]
    return logistic(logit(col["elo_home_win_prob"]) + 0.03 * starters + 0.25 * bullpens)


def fake_dataset(seasons: range | list[int] = range(2016, 2026), games: int = 600, seed: int = 11,
                 market: str = MONEYLINE) -> Dataset:
    """Games spread over each season (April to September), with features drawn at random."""
    rng = np.random.default_rng(seed)
    columns = market_columns(market)
    rows, season_of, dates = [], [], []
    for season in seasons:
        start = np.datetime64(f"{season}-04-01")
        days = np.sort(rng.integers(0, 180, games))
        dates.extend(start + days)
        season_of.extend([season] * games)
        rows.append(rng.normal(0, 1, (games, len(columns))))
    x = np.vstack(rows)
    n = len(x)
    col = {name: i for i, name in enumerate(columns)}
    x[:, col["elo_home_win_prob"]] = logistic(0.15 + rng.normal(0, 0.35, n))
    for side in ("home", "away"):
        x[:, col[f"{side}_sp_game_score"]] = rng.normal(50, 8, n)
        x[:, col[f"{side}_rotation_game_score"]] = rng.normal(50, 3, n)
        x[:, col[f"{side}_bp_fip_30d"]] = rng.normal(4.2, 0.5, n)
        x[:, col[f"{side}_pythag"]] = logistic(rng.normal(0, 0.2, n))
        x[:, col[f"{side}_sp_game_score"]][rng.random(n) < 0.03] = np.nan  # a few debuts
    x[:, col["season_day"]] = rng.integers(1, 180, n)
    truth = true_home_chance(x, columns)
    home_win = (rng.random(n) < truth).astype(float)
    runs = rng.poisson(4.5, (n, 2)).astype(float)
    return Dataset(
        columns=columns, game_ids=[f"G{i:06d}" for i in range(n)], seasons=np.array(season_of),
        dates=np.array(dates, dtype="datetime64[D]"), away_team=rng.integers(1, 31, n),
        home_team=rng.integers(1, 31, n), X=x, home_win=home_win, away_runs=runs[:, 0], home_runs=runs[:, 1],
        scheduled_innings=np.full(n, 9), feature_version="testversion1", extra={"truth": truth},
    )


def store_features(engine: Engine, rows: list[dict[str, Any]], version: str = "testversion1") -> None:
    """Put made-up rows straight into a features table (no games needed: the table has no links)."""
    FEATURES_METADATA.create_all(engine)
    full = []
    for row in rows:
        values: dict[str, Any] = dict.fromkeys(FEATURE_COLUMNS, 0.5)
        values.update(scheduled_innings=9, away_runs=3, home_runs=4, feature_version=version,
                      built_at=datetime(2026, 12, 21, tzinfo=UTC))
        values.update(row)
        if "home_win" not in row:
            values["home_win"] = (1 if values["home_runs"] > values["away_runs"] else
                                  0 if values["home_runs"] < values["away_runs"] else None)
        values["total_runs"] = (None if values["home_runs"] is None
                                else values["away_runs"] + values["home_runs"])
        full.append(values)
    with engine.begin() as connection:
        connection.execute(insert(features_table), full)


def feature_rows(season: int, count: int, start: date | None = None, **changes: Any) -> list[dict[str, Any]]:
    """Plain rows for one season, a game a day from April 1."""
    start = start or date(season, 4, 1)
    rows = []
    for i in range(count):
        row = {"game_id": f"T{season}{i:05d}", "season": season, "us_date": start + timedelta(days=i),
               "away_team_id": 1, "home_team_id": 2, "home_runs": 4 + i % 2 * -2, "away_runs": 3}
        row.update(changes)
        rows.append(row)
    return rows


SMALL_GRID = {
    "PS5_MODEL_LIGHTGBM_NUM_LEAVES": "[3, 5]",
    "PS5_MODEL_LIGHTGBM_ROUNDS": "[20, 40]",
    "PS5_MODEL_LIGHTGBM_MIN_DATA_IN_LEAF": "[20]",
    "PS5_MODEL_LIGHTGBM_LAMBDA_L2": "[1.0]",
    "PS5_MODEL_LIGHTGBM_LEARNING_RATE": "0.1",
    "PS5_MODEL_LOGISTIC_PENALTIES": "[1.0, 100.0]",
}


def store_dataset(engine: Engine, data: Dataset) -> None:
    """Put a made-up Dataset into a features table, as build-features would."""
    rows = []
    for i, game_id in enumerate(data.game_ids):
        row: dict[str, Any] = {name: (None if np.isnan(v) else float(v)) for name, v in zip(data.columns, data.X[i],
                                                                                          strict=True)}
        row.update(game_id=game_id, season=int(data.seasons[i]), us_date=data.dates[i].astype(object),
                   away_team_id=int(data.away_team[i]), home_team_id=int(data.home_team[i]),
                   home_win=int(data.home_win[i]), away_runs=int(data.away_runs[i]),
                   home_runs=int(data.home_runs[i]))
        rows.append(row)
    store_features(engine, rows, version=data.feature_version)
