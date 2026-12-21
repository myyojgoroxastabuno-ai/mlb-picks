"""The features table as number arrays for the models, with the final-exam season locked away.

Nothing here reads the final-exam season (2026, setting success.final_exam_season) unless
asked with final=True, which only `python manage.py train --final` does, once, at the end
of Phase 5. The SQL query itself leaves those rows out, so no model, tuning step or chart
can see them by accident.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from sqlalchemy import Engine, inspect, select

from src.data.errors import DataError
from src.features.build import ALL_FEATURES, features_table

MONEYLINE = "moneyline"
TOTAL = "total"


def market_columns(market: str) -> list[str]:
    """The feature columns a market's model may use (the weather is for totals only)."""
    return [c for f in ALL_FEATURES if market in f.markets for c in f.columns()]


class FinalExamLockedError(DataError):
    """Something asked for the final-exam season before the final exam."""


class NoFeaturesError(DataError):
    """The features table is missing or has no rows for the seasons asked for."""


@dataclass
class Dataset:
    """Games as rows of numbers: X holds the features (NaN = unknown), y what happened."""

    columns: list[str]
    game_ids: list[str]
    seasons: np.ndarray
    dates: np.ndarray  # numpy datetime64[D]
    away_team: np.ndarray
    home_team: np.ndarray
    X: np.ndarray
    home_win: np.ndarray  # 1.0, 0.0, or NaN for a tie
    away_runs: np.ndarray
    home_runs: np.ndarray
    scheduled_innings: np.ndarray
    feature_version: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def __len__(self) -> int:
        return len(self.game_ids)

    def col(self, name: str) -> np.ndarray:
        return self.X[:, self.columns.index(name)]

    def take(self, mask: np.ndarray) -> Dataset:
        """The rows where mask is true (or at the given positions)."""
        return Dataset(self.columns, [g for g, keep in zip(self.game_ids, _as_mask(mask, len(self)), strict=True)
                                      if keep], self.seasons[mask], self.dates[mask], self.away_team[mask],
                       self.home_team[mask], self.X[mask], self.home_win[mask], self.away_runs[mask],
                       self.home_runs[mask], self.scheduled_innings[mask], self.feature_version, dict(self.extra))

    def seasons_in(self, seasons: Iterable[int]) -> Dataset:
        return self.take(np.isin(self.seasons, list(seasons)))

    @property
    def months(self) -> np.ndarray:
        return (self.dates.astype("datetime64[M]").astype(int) % 12) + 1


def _as_mask(mask: np.ndarray, n: int) -> np.ndarray:
    if mask.dtype == bool:
        return mask
    out = np.zeros(n, dtype=bool)
    out[mask] = True
    return out


def load_dataset(engine: Engine, settings: Any, seasons: Sequence[int], market: str = MONEYLINE,
                 final: bool = False, results_only: bool = True) -> Dataset:
    """The stored features of these seasons. Moneyline leaves out ties; totals leave out 7-inning games.

    results_only=False keeps games without a result yet (for predicting them).
    """
    exam = settings.success.final_exam_season
    wanted = sorted(set(seasons))
    if exam in wanted and not final:
        raise FinalExamLockedError(
            f"{exam} is the final exam: no model may read it until python manage.py train --final, which runs once "
            "at the end of Phase 5.")
    if not inspect(engine).has_table("features"):
        raise NoFeaturesError("The features table doesn't exist yet. Run python manage.py build-features first.")
    columns = market_columns(market)
    t = features_table.c
    query = (select(t.game_id, t.season, t.us_date, t.away_team_id, t.home_team_id, t.home_win, t.away_runs,
                    t.home_runs, t.scheduled_innings, t.feature_version, *[t[c] for c in columns])
             .where(t.season.in_(wanted)).order_by(t.us_date, t.game_id))
    with engine.connect() as connection:
        rows = list(connection.execute(query))
    if market == MONEYLINE:
        rows = [r for r in rows if r.home_win is not None or (not results_only and r.home_runs is None)]
    else:
        rows = [r for r in rows if r.scheduled_innings == 9 and (r.home_runs is not None or not results_only)]
    if not rows:
        raise NoFeaturesError(f"No features stored for {', '.join(map(str, wanted))}. "
                              "Run python manage.py build-features first.")
    versions = {r.feature_version for r in rows}
    if len(versions) > 1:
        raise NoFeaturesError("The features table mixes feature versions. Run python manage.py build-features "
                              "for every season.")
    n_fixed = 10
    return Dataset(
        columns=columns,
        game_ids=[r.game_id for r in rows],
        seasons=np.array([r.season for r in rows], dtype=int),
        dates=np.array([r.us_date for r in rows], dtype="datetime64[D]"),
        away_team=np.array([r.away_team_id for r in rows], dtype=int),
        home_team=np.array([r.home_team_id for r in rows], dtype=int),
        X=np.array([[np.nan if v is None else v for v in r[n_fixed:]] for r in rows], dtype=float),
        home_win=np.array([np.nan if r.home_win is None else r.home_win for r in rows], dtype=float),
        away_runs=np.array([np.nan if r.away_runs is None else r.away_runs for r in rows], dtype=float),
        home_runs=np.array([np.nan if r.home_runs is None else r.home_runs for r in rows], dtype=float),
        scheduled_innings=np.array([r.scheduled_innings for r in rows], dtype=int),
        feature_version=versions.pop(),
    )
