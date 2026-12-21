"""The work behind python manage.py train and models: train, test, save, report.

    python manage.py train    walk-forward test LightGBM and the logistic regression on the
                              development seasons, keep the better one, train the candidate
                              through the last development season, save it under models/ and
                              write reports/model_report_<version>.md with its charts
    python manage.py models   list every saved model and its status

promote and rollback are in registry.py; predict is in predict.py.
"""

from __future__ import annotations

import csv
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from src.config import Config
from src.data.odds_history import market_home_chances
from src.features.build import Names
from src.model.dataset import MONEYLINE, Dataset, load_dataset
from src.model.registry import Entry, Registry, save_candidate
from src.model.report import pooled, reliability_svg, render
from src.model.train import Trainer, WalkForward, label, train_candidate, walk_forward
from src.timeutil import format_manila


@dataclass
class TrainResult:
    entry: Entry
    walk: WalkForward
    report: Path

    def summary(self) -> str:
        c2 = self.walk.criterion2
        return (f"{self.entry.version} saved as a candidate: {label(self.walk.winner)} won the walk-forward "
                f"(log loss {self.walk.pooled[self.walk.winner]:.4f}); criterion 2 against Elo + starters "
                f"{'met' if c2.passed else 'not met'} (gain {c2.gain.gain:+.4f}, 95% range {c2.gain.low:+.4f} to "
                f"{c2.gain.high:+.4f}, better in {c2.seasons_won} of {c2.seasons} seasons)")


def training_seasons(config: Config) -> list[int]:
    """2016 to the last development season: never the final exam."""
    s = config.settings
    return list(range(s.model.first_train_season, max(s.success.dev_seasons) + 1))


def team_namer(engine: Engine) -> Callable[[int], str]:
    names = Names.load(engine)
    latest: dict[int, tuple[int, str]] = {}
    for (season, team), name in names.team_names.items():
        if team not in latest or season > latest[team][0]:
            latest[team] = (season, name)
    return lambda team: latest.get(team, (0, str(team)))[1]


def save_walk_forward(path: Path, wf: WalkForward) -> None:
    """Every walk-forward chance, one row per game: Phase 5's blend and backtest read these."""
    names = list(wf.runs[0].chances)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["game_id", "season", "us_date", "counted", "home_win", *names, "lightgbm_raw",
                         "logistic_raw"])
        for run in wf.runs:
            t = run.test
            for i, game_id in enumerate(t.game_ids):
                cells = [f"{run.chances[n][i]:.6f}" if np.isfinite(run.chances[n][i]) else "" for n in names]
                writer.writerow([game_id, int(t.seasons[i]), str(t.dates[i]), int(run.counted), int(t.home_win[i]),
                                 *cells, f"{run.raw['lightgbm'][i]:.6f}", f"{run.raw['logistic'][i]:.6f}"])


def train_job(config: Config, engine: Engine, registry: Registry, now: datetime,
              progress: Callable[[str], None] | None = None, data: Dataset | None = None) -> TrainResult:
    settings = config.settings
    data = data if data is not None else load_dataset(engine, settings, training_seasons(config), MONEYLINE)
    trainer = Trainer(data, settings)
    with Session(engine) as session:
        def market(seasons: list[int], moment: str) -> dict[str, float]:
            return market_home_chances(session, seasons, moment)

        wf = walk_forward(data, settings, market=market, progress=progress, trainer=trainer)
    if progress:
        progress(f"Training the candidate ({label(wf.winner)}) on {settings.model.first_train_season}-"
                 f"{max(settings.success.dev_seasons)}")
    candidate = train_candidate(trainer, wf.winner)
    entry = save_candidate(registry, candidate, wf, data, MONEYLINE, now)
    reports = config.root / "reports"
    reports.mkdir(exist_ok=True)
    stem = f"model_report_{entry.version}"
    p = pooled(wf)
    charts = {}
    chart = f"{stem}_reliability.svg"
    (reports / chart).write_text(reliability_svg(
        f"Predicted against actual, {', '.join(str(r.season) for r in wf.counted)}",
        [(label(wf.winner), p.y, p.chances[wf.winner]), ("Elo + starters", p.y, p.chances["elo_sp"])]),
        encoding="utf-8")
    charts["Reliability: the model and Elo + starters"] = chart
    if "market" in p.chances and (~np.isnan(p.chances["market"])).sum() >= 500:
        has = ~np.isnan(p.chances["market"])
        seasons = ", ".join(map(str, sorted(set(p.seasons[has].tolist()))))
        chart = f"{stem}_market.svg"
        (reports / chart).write_text(reliability_svg(
            f"Predicted against actual on games with odds ({seasons})",
            [(label(wf.winner), p.y[has], p.chances[wf.winner][has]),
             ("Market at 3 PM", p.y[has], p.chances["market"][has])]), encoding="utf-8")
        charts["Reliability on games with odds: the model and the market"] = chart
    report = reports / f"{stem}.md"
    report.write_text(render(entry.version, wf, candidate, settings, team_namer(engine), charts,
                             f"{format_manila(now)}, Manila"), encoding="utf-8")
    save_walk_forward(registry.root / entry.folder / "walk_forward.csv", wf)
    entry.report = f"reports/{stem}.md"
    registry.save()
    return TrainResult(entry, wf, report)


def models_table(registry: Registry) -> str:
    """Every saved model, newest last."""
    if not registry.entries:
        return "No saved models yet. Train one with python manage.py train."
    rows = [("Version", "Status", "Model", "Trained on", "Walk-forward log loss", "Criterion 2", "Report")]
    for e in registry.entries:
        wf = e.walk_forward
        c2 = wf.get("criterion_2", {})
        rows.append((e.version, e.status, e.learner, f"{e.trained_seasons[0]}-{e.trained_seasons[1]}",
                     f"{wf.get('pooled_log_loss', {}).get(e.learner, float('nan')):.4f}",
                     "met" if c2.get("passed") else "not met", e.report or "-"))
    widths = [max(len(str(row[i])) for row in rows) for i in range(len(rows[0]))]
    lines = ["  ".join(str(cell).ljust(w) for cell, w in zip(row, widths, strict=True)).rstrip() for row in rows]
    live = [e.version for e in registry.entries if e.status == "live"]
    lines += ["", f"Live: {', '.join(live) if live else 'none yet (promote a candidate before the paper test)'}."]
    return "\n".join(lines)
