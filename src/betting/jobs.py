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
from datetime import date, datetime
from pathlib import Path

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from src.betting.backtest import Backtest, run_backtest, summarize
from src.betting.backtest_report import bankroll_svg, bets_csv
from src.betting.backtest_report import render as render_backtest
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
from src.betting.gate import GateResult, evaluate, from_backtest
from src.config import Config
from src.data.odds_history import market_home_chances, market_prices
from src.data.tables import Game
from src.model.predict import choose
from src.model.registry import Entry, Registry, paper_test_running
from src.timeutil import format_manila, to_manila


def load_games(engine: Engine, registry: Registry, entry: Entry) -> Games:
    """Every walk-forward game of a saved model, with the stored market chances, prices and first pitches."""
    return attach_stored_odds(engine, read_walk_forward(registry.root / entry.folder / "walk_forward.csv",
                                                        entry.learner))


def attach_stored_odds(engine: Engine, games: Games) -> Games:
    """These games with the market chances, reference prices and first pitches stored in data/mlb.db."""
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
        c = r.criterion_fit
        low, high = c.model_range
        text = (f"Blend for {self.entry.version} on {c.games:,} games with odds: model weight "
                f"{c.weights.model_weight:+.3f} ({round(r.level * 100)}% range {low:+.3f} to {high:+.3f}); "
                f"success criterion 3: {r.criterion3}")
        if not r.home_bonus:
            text += f"; the blend for picks has no home bonus ({r.pooled.weights.describe()})"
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
    result = blend_result(games, settings.success.confidence_level, settings.blend.min_games,
                          settings.blend.home_bonus)
    reports = config.root / "reports"
    reports.mkdir(exist_ok=True)
    report = reports / f"blend_{entry.version}.md"
    report.write_text(render(result, entry.version, f"{format_manila(now)}, Manila"), encoding="utf-8")
    saved = None
    if save:
        saved = result.settings_weights
        save_weights(config.root / "config" / "settings.toml", saved)
    return BlendJob(entry, result, report, saved)


@dataclass
class BacktestJob:
    entry: Entry
    backtest: Backtest
    report: Path

    def summary(self) -> str:
        bt = self.backtest
        if not bt.runs:
            return f"Backtest for {self.entry.version}: no development season has odds yet"
        s = summarize(bt.singles, bt.level)
        leans = [x.clv for x in bt.leans if x.clv is not None]
        text = (f"Backtest for {self.entry.version} on {', '.join(map(str, bt.runs))}: {s.bets} strong picks, "
                f"{s.won} won, profit {s.profit:+,.0f} PHP")
        if s.bets:
            text += f", ROI {s.roi.mean:+.1%} (likely {s.roi.low:+.1%} to {s.roi.high:+.1%})"
        if leans:
            text += f"; {len(bt.leans):,} shadow leans, average CLV {sum(leans) / len(leans) * 100:+.2f} points"
        return text


def backtest_seasons(config: Config, first: int | None, last: int | None) -> list[int]:
    """The development seasons from first to last; 2026, the final exam, is never one of them."""
    dev = sorted(config.settings.success.dev_seasons)
    first = dev[0] if first is None else first
    last = dev[-1] if last is None else last
    exam = config.settings.success.final_exam_season
    if first <= exam <= last:
        raise BlendError(f"{exam} is the final exam: it's replayed only once, by python manage.py train --final, "
                         "when its odds exist. Pick development seasons, like --from 2021 --to 2025.")
    seasons = [s for s in dev if first <= s <= last]
    if not seasons:
        raise BlendError(f"No development season between {first} and {last}. They are {', '.join(map(str, dev))}.")
    return seasons


def backtest_job(config: Config, engine: Engine, registry: Registry, now: datetime, first: int | None = None,
                 last: int | None = None, version: str | None = None) -> BacktestJob:
    settings = config.settings
    seasons = backtest_seasons(config, first, last)
    entry = choose(registry, version)
    games = load_games(engine, registry, entry)
    bt = run_backtest(games, seasons, settings, entry.version)
    reports = config.root / "reports"
    reports.mkdir(exist_ok=True)
    stem = f"backtest_{to_manila(now).date().isoformat()}"
    charts = {}
    for season, run in bt.runs.items():
        name = f"{stem}_{season}.svg"
        (reports / name).write_text(bankroll_svg(run), encoding="utf-8")
        charts[season] = name
    if bt.runs:
        (reports / f"{stem}_bets.csv").write_text(bets_csv(bt), encoding="utf-8", newline="\n")
    report = reports / f"{stem}.md"
    report.write_text(render_backtest(bt, settings, f"{format_manila(now)}, Manila", charts), encoding="utf-8")
    return BacktestJob(entry, bt, report)


@dataclass
class GateJob:
    result: GateResult
    report: Path
    note: str  # why it ran on a backtest, when it did


def gate_job(config: Config, engine: Engine, registry: Registry, now: datetime,
             version: str | None = None, live: Engine | None = None, today: date | None = None) -> GateJob:
    """The go-live gate: on the paper test's own data (live.db) once it has started, else a rehearsal on the
    backtest. `today` is the US date to judge as of (default: the current slate)."""
    settings = config.settings
    start = settings.paper_test.start_date
    if start and live is not None:
        from src.pipeline.paper_test import gate_data, paper_span
        from src.timeutil import slate_date

        span = paper_span(settings, today or slate_date(now))
        if span is not None:
            with Session(live) as session:
                result = evaluate(gate_data(session, settings, span, now), settings)
            note = (f"The paper test ran from {span.first} to {span.last}: this is its gate." if span.over else
                    f"The paper test started on {span.first} (day {span.day} of {span.days}): this is its gate so "
                    f"far. Only the full {span.weeks} weeks can pass it.")
            return GateJob(result, _gate_report(config, now, "the paper test's own data", note, result), note)
    note = ("The paper test hasn't started, so this is a rehearsal on the backtest." if not start else
            f"The paper test starts on {start}, so this is a rehearsal on the backtest.")
    entry = choose(registry, version)
    games = load_games(engine, registry, entry)
    bt = run_backtest(games, backtest_seasons(config, None, None), settings, entry.version, what_if=())
    result = evaluate(from_backtest(bt), settings)
    return GateJob(result, _gate_report(config, now, f"model {entry.version}", note, result), note)


def _gate_report(config: Config, now: datetime, what: str, note: str, result: GateResult) -> Path:
    reports = config.root / "reports"
    reports.mkdir(exist_ok=True)
    report = reports / f"gate_{to_manila(now).date().isoformat()}.md"
    report.write_text(f"# Go-live gate: {result.verdict}\n\nRun {format_manila(now)}, Manila, on {what}. {note}\n\n"
                      f"```text\n{result.render()}```\n", encoding="utf-8")
    return report
