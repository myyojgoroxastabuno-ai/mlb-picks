"""The work behind python manage.py blend, backtest and gate.

    python manage.py blend      fit the blend on every development season with odds, write
                                reports/blend_<version>.md (success criterion 3); --save writes
                                the weights into config/settings.toml
    python manage.py backtest   replay each season with odds day by day (Phase 5, step 8)
    python manage.py gate       the go-live gate (Phase 5, step 9)

The games come from the model's walk-forward file (its chances, each made without seeing its
season) joined with the odds stored in data/mlb.db, read fresh so that seasons added later
(the paid month) join without retraining the model.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from src.betting.blend import (
    BlendError,
    BlendResult,
    BlendWeights,
    Games,
    attach_odds,
    blend_result,
    read_walk_forward,
    render,
    save_weights,
)
from src.config import Config
from src.data.odds_history import market_home_chances, market_prices
from src.data.tables import Game
from src.model.predict import choose
from src.model.registry import Entry, Registry, paper_test_running
from src.timeutil import format_manila, to_manila


def load_games(engine: Engine, registry: Registry, entry: Entry) -> Games:
    """Every walk-forward game of a saved model, with the stored market chances, prices and first pitches."""
    games = read_walk_forward(registry.root / entry.folder / "walk_forward.csv", entry.learner)
    seasons = sorted(set(games.seasons.tolist()))
    with Session(engine) as session:
        market = market_home_chances(session, seasons, "3pm")
        close = market_home_chances(session, seasons, "closing")
        prices = market_prices(session, seasons, "3pm")
        pitches = {game_id: pitch for game_id, pitch in session.execute(
            select(Game.game_id, Game.first_pitch_utc).where(Game.season.in_(seasons)))}
    return attach_odds(games, market, close, prices, pitches)


@dataclass
class BlendJob:
    entry: Entry
    result: BlendResult
    report: Path
    saved: BlendWeights | None  # what went into config/settings.toml, when --save asked for it

    def summary(self) -> str:
        r = self.result
        low, high = r.pooled.model_range
        text = (f"Blend for {self.entry.version} on {r.pooled.games:,} games with odds: model weight "
                f"{r.pooled.weights.model_weight:+.3f} ({round(r.level * 100)}% range {low:+.3f} to {high:+.3f}); "
                f"success criterion 3: {r.criterion3}")
        if self.saved is not None:
            text += ("; settings now " + self.saved.describe() if not self.saved.market_only
                     else "; settings stay market-only")
        return text


def blend_job(config: Config, engine: Engine, registry: Registry, now: datetime, save: bool = False,
              version: str | None = None) -> BlendJob:
    settings = config.settings
    if save and paper_test_running(settings, to_manila(now).date()):
        raise BlendError("The paper test is running, so the blend is frozen with the model: its weights are refitted "
                         "only between seasons. Run python manage.py blend without --save to see the report.")
    entry = choose(registry, version)
    games = load_games(engine, registry, entry)
    result = blend_result(games, settings.success.confidence_level, settings.blend.min_games)
    reports = config.root / "reports"
    reports.mkdir(exist_ok=True)
    report = reports / f"blend_{entry.version}.md"
    report.write_text(render(result, entry.version, f"{format_manila(now)}, Manila"), encoding="utf-8")
    saved = None
    if save:
        saved = result.settings_weights
        save_weights(config.root / "config" / "settings.toml", saved)
    return BlendJob(entry, result, report, saved)
