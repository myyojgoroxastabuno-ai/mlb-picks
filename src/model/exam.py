"""The 2026 final exam: run once, reported as it comes out, and never tuned on.

    python manage.py train --final

Model part (Myyo's choice: now): the saved candidate, already trained on every season through
2025, predicts every 2026 game once. The model and the baselines saved beside it are scored, and
success criterion 2's 2026 part asks that the model isn't worse than Elo with starters: its 2026
log loss no higher on the same games. Its chances are kept in models/<version>/final_exam.csv.

Market part (later): when the paid month brings 2026's odds, the same command runs the blend
(success criterion 3 on 2026) and the backtest on 2026, once.

Both parts are written into models/registry.json, so neither can run twice.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
from sqlalchemy import Engine

from src.betting.backtest import run_backtest
from src.betting.backtest_report import bankroll_svg
from src.betting.backtest_report import render as render_backtest
from src.betting.blend import BlendError, blend_result, concat, read_walk_forward
from src.betting.blend import render as render_blend
from src.betting.jobs import attach_stored_odds, load_games
from src.config import Config
from src.data.errors import DataError
from src.model.dataset import MONEYLINE, Dataset, load_dataset
from src.model.metrics import Gain, log_loss, log_losses, paired_bootstrap, summary
from src.model.predict import check_features, choose
from src.model.registry import Entry, Registry, load_model
from src.model.report import DASH, MONTHS, reliability_svg
from src.model.train import label
from src.timeutil import format_manila

BASELINE_LABELS = {"elo_sp": "Elo with starters", "pythagorean": "Pythagorean", "home": "Always the home team"}


class ExamError(DataError):
    """The final exam can't run (or already ran). The message says why."""


@dataclass
class ModelExam:
    entry: Entry
    data: Dataset
    chances: dict[str, np.ndarray]  # the model (by its learner's name) and each baseline
    gain: Gain  # the model's log-loss gain over Elo with starters
    report: Path

    @property
    def not_worse(self) -> bool:
        return self.gain.gain >= 0

    def summary(self) -> str:
        g = self.gain
        return (f"Final exam, model part, for {self.entry.version} on {len(self.data):,} games of 2026: log loss "
                f"{log_loss(self.data.home_win, self.chances[self.entry.learner]):.4f} against Elo with starters' "
                f"{log_loss(self.data.home_win, self.chances['elo_sp']):.4f} (gain {g.gain:+.4f}, 95% range "
                f"{g.low:+.4f} to {g.high:+.4f}); criterion 2's 2026 part {'met' if self.not_worse else 'not met'}")


def exam_entry(registry: Registry, version: str | None, market: str = MONEYLINE) -> Entry:
    """The model the exam is for: the one asked for, else the live one, else the newest candidate.

    Each market (moneyline now, totals in week 10) has its own exam, for one model only."""
    entry = choose(registry, version, market)
    done = [e for e in registry.entries if e.market == entry.market and e.final_exam and e.final_exam.get("model")]
    if done and done[0].version != entry.version:
        raise ExamError(f"The final exam already ran, for {done[0].version}: it runs once, for one model. Its report "
                        f"is {done[0].final_exam['model']['report']}.")  # type: ignore[index]
    return entry


def model_part(config: Config, engine: Engine, registry: Registry, entry: Entry, now: datetime) -> ModelExam:
    settings = config.settings
    exam = settings.success.final_exam_season
    if entry.final_exam and entry.final_exam.get("model"):
        raise ExamError(f"The final exam's model part already ran for {entry.version} on "
                        f"{entry.final_exam['model']['ran_utc'][:10]}; it runs once. Its report is "
                        f"{entry.final_exam['model']['report']}.")
    data = load_dataset(engine, settings, [exam], MONEYLINE, final=True)
    check_features(entry, data)
    saved = load_model(registry, entry)
    chances = {entry.learner: saved.chances(data), **{name: b.predict(data) for name, b in saved.baselines.items()}}
    y = data.home_win
    gain = paired_bootstrap(log_losses(y, chances[entry.learner]), log_losses(y, chances["elo_sp"]),
                            settings.success.confidence_level)
    folder = registry.root / entry.folder
    _save_chances(folder / "final_exam.csv", data, chances, entry.learner)
    reports = config.root / "reports"
    reports.mkdir(exist_ok=True)
    stem = f"final_exam_{entry.version}"
    chart = f"{stem}_reliability.svg"
    (reports / chart).write_text(reliability_svg(
        f"Predicted against actual, {exam} (the final exam)",
        [(label(entry.learner), y, chances[entry.learner]), ("Elo + starters", y, chances["elo_sp"])]),
        encoding="utf-8")
    result = ModelExam(entry, data, chances, gain, reports / f"{stem}.md")
    result.report.write_text(render_model_part(result, settings, f"{format_manila(now)}, Manila", chart),
                             encoding="utf-8")
    entry.final_exam = {"model": {
        "ran_utc": now.isoformat(timespec="seconds"), "season": exam, "games": len(data),
        "log_loss": {name: round(log_loss(y, p), 5) for name, p in chances.items()},
        "gain_vs_elo_sp": {"gain": round(gain.gain, 5), "low": round(gain.low, 5), "high": round(gain.high, 5)},
        "criterion_2_part": "met" if result.not_worse else "not met",
        "report": f"reports/{stem}.md"}, "market": None}
    entry.note(now, "final exam", f"model part on {len(data):,} games of {exam}: criterion 2's 2026 part "
                                  f"{'met' if result.not_worse else 'not met'}")
    registry.save()
    return result


def _save_chances(path: Path, data: Dataset, chances: dict[str, np.ndarray], learner: str) -> None:
    """The exam's chances in the walk-forward file's layout, so the market part can read them the same way."""
    names = [learner, *[n for n in chances if n != learner]]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["game_id", "season", "us_date", "counted", "home_win", *names])
        for i, game_id in enumerate(data.game_ids):
            writer.writerow([game_id, int(data.seasons[i]), str(data.dates[i]), 1, int(data.home_win[i]),
                             *[f"{chances[n][i]:.6f}" for n in names]])


def render_model_part(result: ModelExam, settings: Any, when: str, chart: str) -> str:
    entry, data, y = result.entry, result.data, result.data.home_win
    exam = settings.success.final_exam_season
    mine = result.chances[entry.learner]
    g = result.gain
    wf = entry.walk_forward
    c2 = wf.get("criterion_2", {})
    dev_ll = wf.get("pooled_log_loss", {}).get(entry.learner)
    cal = favored_side_calibration_from(mine, y)
    verdict = ("**met**: the model's log loss was no higher than Elo with starters' on the same games" if
               result.not_worse else "**not met**: the model's log loss was higher than Elo with starters'")
    nan = float("nan")
    overall = ("Criterion 2 as a whole also needed the development seasons to pass first (a gain over Elo with "
               "starters with its whole 95% range above zero, and in at least 4 of 6 seasons). They didn't: the gain "
               f"was {c2.get('gain', nan):+.4f} a game with a range of {c2.get('low', nan):+.4f} to "
               f"{c2.get('high', nan):+.4f}, better in {c2.get('seasons_won', 0)} of {c2.get('seasons', 0)} seasons. "
               f"So criterion 2 as a whole is not met, whatever {exam} says."
               if not c2.get("passed") else
               "The development seasons' part of criterion 2 was met, so criterion 2 as a whole is "
               + ("met." if result.not_worse else "not met."))
    lines = [
        f"# The {exam} final exam: model {entry.version}", "",
        f"Run once, {when}. The model ({label(entry.learner)}) was trained on {entry.trained_seasons[0]}"
        f"{DASH}{entry.trained_seasons[1]} and frozen before this; it had never seen a {exam} game. These results are "
        "reported as they came out, and nothing is tuned on them. The market part (the blend and the backtest on "
        f"{exam}) waits for {exam}'s odds from the paid month.", "",
        "## In plain words", "",
        f"On {len(data):,} games of {exam}, the model's log loss was **{log_loss(y, mine):.4f}**, against "
        f"{log_loss(y, result.chances['elo_sp']):.4f} for Elo with starters: a gain of {g.gain:+.4f} a game, with "
        f"a 95% range of {g.low:+.4f} to {g.high:+.4f}. Success criterion 2's {exam} part (the model isn't worse "
        f"than Elo with starters) is {verdict}. {overall}", "",
        (f"In the development seasons the model's log loss was {dev_ll:.4f}; in {exam} it was "
         f"{log_loss(y, mine):.4f}." if dev_ll else ""),
        f"Its favored side was given {cal[0]:.1%} on average and won {cal[1]:.1%} of the time.", "",
        f"## Measures on {exam}", "",
        "| Model | Log loss | Brier score | Accuracy | Calibration error |", "|---|---|---|---|---|",
    ]
    for name, p in result.chances.items():
        m = summary(y, p)
        title = f"The model ({label(name)})" if name == entry.learner else BASELINE_LABELS.get(name, name)
        lines.append(f"| {title} | {m['log_loss']:.4f} | {m['brier']:.4f} | {m['accuracy']:.1%} | "
                     f"{m['calibration_error']:.3f} |")
    lines += ["", "Log loss: lower is better (always 50% scores 0.693). Brier: the average squared miss, lower is "
              "better. Accuracy: how often the side given more than 50% won. Calibration error: how far the chances "
              "were from what happened, on average.", "",
              "## The model's gain over each baseline", "",
              "| Baseline | Gain a game | 95% range |", "|---|---|---|"]
    for name, p in result.chances.items():
        if name == entry.learner:
            continue
        gain = paired_bootstrap(log_losses(y, mine), log_losses(y, p), settings.success.confidence_level)
        lines.append(f"| {BASELINE_LABELS.get(name, name)} | {gain.gain:+.4f} | {gain.low:+.4f} to "
                     f"{gain.high:+.4f} |")
    lines += ["", "## By month", "",
              "| Month | Games | The model | Elo with starters | Gain |", "|---|---|---|---|---|"]
    names = np.array([MONTHS.get(int(m), "Other") for m in data.months])
    for month in ("April", "May", "June", "July", "August", "September", "October"):
        inside = names == month
        if inside.any():
            a, b = log_loss(y[inside], mine[inside]), log_loss(y[inside], result.chances["elo_sp"][inside])
            lines.append(f"| {month} | {int(inside.sum()):,} | {a:.4f} | {b:.4f} | {b - a:+.4f} |")
    lines += ["", "April includes the few March openers, and October the postseason's November games.", "",
              "## Calibration", "", f"![Predicted against actual, {exam}]({chart})", "",
              "## Honest notes", "",
              f"- One season is about {len(data):,} games, so gains of a few thousandths can come from luck; the "
              "95% ranges say how much.",
              "- Like training, the exam knows who actually started each game, because history doesn't record the "
              "probable starters; live picks use the announced probable starters.",
              f"- After this, nothing is tuned again until the paper test ends, and {exam} is no longer a clean test.",
              ""]
    return "\n".join(lines)


def favored_side_calibration_from(chance: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    home = chance >= 0.5
    return float(np.where(home, chance, 1 - chance).mean()), float(np.where(home, y, 1 - y).mean())


# ---------------------------------------------------------------- the market part, once 2026's odds exist


@dataclass
class MarketExam:
    entry: Entry
    games: int  # 2026 games with odds
    report: Path
    criterion3: str

    def summary(self) -> str:
        return (f"Final exam, market part, for {self.entry.version} on {self.games:,} games of 2026 with odds: "
                f"success criterion 3 {self.criterion3}")


def market_part(config: Config, engine: Engine, registry: Registry, entry: Entry, now: datetime) -> MarketExam | None:
    """The blend and the backtest on 2026, once; None while 2026 has no odds."""
    settings = config.settings
    exam = settings.success.final_exam_season
    record = entry.final_exam or {}
    if not record.get("model"):
        raise ExamError("The market part comes after the model part: run python manage.py train --final.")
    if record.get("market"):
        raise ExamError(f"The final exam's market part already ran for {entry.version} on "
                        f"{record['market']['ran_utc'][:10]}; it runs once. Its report is "
                        f"{record['market']['report']}.")
    path = registry.root / entry.folder / "final_exam.csv"
    exam_games = attach_stored_odds(engine, read_walk_forward(path, entry.learner))
    if not (~np.isnan(exam_games.market)).any():
        return None
    level = settings.success.confidence_level
    try:
        blend = blend_result(exam_games, level, settings.blend.min_games, settings.blend.home_bonus)
    except BlendError as err:
        raise ExamError(f"The {exam} blend can't be fitted: {err}") from err
    # the same replay as python manage.py backtest, with every development game before it for the monthly refits
    bt = run_backtest(concat(load_games(engine, registry, entry), exam_games), [exam], settings, entry.version)
    run = bt.runs[exam]
    reports = config.root / "reports"
    stem = f"final_exam_{entry.version}_market"
    (reports / f"{stem}_{exam}.svg").write_text(bankroll_svg(run), encoding="utf-8")
    when = f"{format_manila(now)}, Manila"
    text = (f"# The {exam} final exam, market part: model {entry.version}\n\nRun once, {when}, on {exam}'s odds. "
            "Reported as it came out.\n\n" + render_blend(blend, entry.version, when).split("\n", 2)[2]
            + "\n" + render_backtest(bt, settings, when, {exam: f"{stem}_{exam}.svg"}).split("\n", 2)[2])
    report = reports / f"{stem}.md"
    report.write_text(text, encoding="utf-8")
    record["market"] = {"ran_utc": now.isoformat(timespec="seconds"), "games": int((~np.isnan(exam_games.market))
                                                                                   .sum()),
                        "criterion_3": blend.criterion3, "report": f"reports/{stem}.md"}
    entry.final_exam = record
    entry.note(now, "final exam", f"market part on {exam}: criterion 3 {blend.criterion3}")
    registry.save()
    return MarketExam(entry, record["market"]["games"], report, blend.criterion3)
