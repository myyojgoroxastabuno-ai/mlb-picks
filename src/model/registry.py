"""Saved model versions: models/registry.json lists them, and each has its own folder of files.

    candidate  trained and tested, not used for picks yet
    live       the model the daily picks use (one per market)
    retired    used before; rollback brings the latest one back

The files are plain: LightGBM's own text file, the rest JSON. No pickles, so loading a
model can't run hidden code, and a saved model gives exactly the same chances every time.

Promotion follows the Brief:
- the first model of a market may always become live;
- while the paper test runs (settings paper_test.start_date, for paper_test.weeks), the
  model is frozen and promote refuses;
- in paper mode outside a running test, a changed model may become live, and it starts a
  fresh 8-week paper test (set paper_test.start_date to its first day);
- in live mode, a challenger must beat the live model's logged 3 PM chances on the latest
  1,000 finished games (model.challenger_window_games), on games it never trained on.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import lightgbm as lgb
import numpy as np

from src.data.errors import DataError
from src.model.baselines import HomeRate, SmallLogistic
from src.model.baselines import from_dict as baseline_from_dict
from src.model.calibrate import Calibrator
from src.model.dataset import MONEYLINE, Dataset
from src.model.metrics import log_loss
from src.model.train import GBM, Candidate, WalkForward

REGISTRY_FILE = "registry.json"
STATUSES = ("candidate", "live", "retired")
PREFIX = {MONEYLINE: "ml", "total": "tot"}


class RegistryError(DataError):
    """A registry request that can't be done. The message says why and what to do."""


@dataclass
class Entry:
    """One saved model version."""

    version: str
    market: str
    learner: str  # lightgbm or logistic
    status: str
    created_utc: str
    feature_version: str
    inputs: list[str]
    trained_seasons: list[int]  # [first, last]
    trained_through: str  # the last US date of training data, YYYY-MM-DD
    tuned_on: int
    calibrated_on: int
    setting: dict[str, Any]
    calibration: str  # in plain words
    walk_forward: dict[str, Any]  # pooled log losses and success criterion 2
    report: str | None = None
    final_exam: dict[str, Any] | None = None  # the 2026 exam's result, once run (Phase 5)
    events: list[dict[str, str]] = field(default_factory=list)  # [{"at", "event", "note"}]

    @property
    def folder(self) -> str:
        return f"models/{self.version}"

    def note(self, at: datetime, event: str, note: str = "") -> None:
        self.events.append({"at": at.isoformat(timespec="seconds"), "event": event, "note": note})


@dataclass
class Registry:
    root: Path
    entries: list[Entry] = field(default_factory=list)

    @property
    def path(self) -> Path:
        return self.root / "models" / REGISTRY_FILE

    @classmethod
    def load(cls, root: Path) -> Registry:
        path = root / "models" / REGISTRY_FILE
        if not path.exists():
            return cls(root)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return cls(root, [Entry(**item) for item in raw["models"]])
        except (ValueError, KeyError, TypeError) as err:
            raise RegistryError(f"models/{REGISTRY_FILE} can't be read ({err}). Get it back with "
                                f"'git checkout models/{REGISTRY_FILE}'.") from err

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps({"models": [asdict(e) for e in self.entries]}, indent=2, sort_keys=False)
        self.path.write_text(text + "\n", encoding="utf-8")

    def get(self, version: str) -> Entry:
        for entry in self.entries:
            if entry.version == version:
                return entry
        known = ", ".join(e.version for e in self.entries) or "none yet"
        raise RegistryError(f"No model {version!r}. Saved models: {known}. List them with python manage.py models.")

    def live(self, market: str = MONEYLINE) -> Entry | None:
        return next((e for e in self.entries if e.market == market and e.status == "live"), None)

    def latest(self, market: str = MONEYLINE) -> Entry | None:
        found = [e for e in self.entries if e.market == market]
        return found[-1] if found else None

    def next_version(self, market: str, now: datetime) -> str:
        stem = f"{PREFIX[market]}-{now:%Y%m%d}"
        taken = {e.version for e in self.entries}
        n = 1
        while f"{stem}-{n}" in taken:
            n += 1
        return f"{stem}-{n}"

    def final_exam_done(self, market: str = MONEYLINE) -> bool:
        """Whether this market's final exam (its model part) has run; each market has its own exam."""
        return any(e.market == market and e.final_exam and e.final_exam.get("model") for e in self.entries)


# ---------------------------------------------------------------- saving and loading models


@dataclass
class SavedModel:
    """A model read back from its folder, ready to give chances."""

    entry: Entry
    model: GBM | SmallLogistic
    calibrator: Calibrator
    baselines: dict[str, HomeRate | SmallLogistic]

    def raw(self, data: Dataset) -> np.ndarray:
        return self.model.predict(data)

    def chances(self, data: Dataset) -> np.ndarray:
        return self.calibrator.apply(self.raw(data))

    def contributions(self, data: Dataset) -> np.ndarray:
        return self.model.contributions(data)

    @property
    def inputs(self) -> list[str]:
        return list(self.model.inputs)


def walk_forward_summary(wf: WalkForward) -> dict[str, Any]:
    c2 = wf.criterion2
    return {
        "winner": wf.winner,
        "pooled_log_loss": {k: round(v, 5) for k, v in wf.pooled.items() if np.isfinite(v)},
        "criterion_2": {"passed": c2.passed, "gain": round(c2.gain.gain, 5), "low": round(c2.gain.low, 5),
                        "high": round(c2.gain.high, 5), "games": c2.gain.games, "seasons_won": c2.seasons_won,
                        "seasons": c2.seasons, "needed": c2.needed},
        "seasons": [r.season for r in wf.runs],
        "counted": [r.season for r in wf.counted],
    }


def save_candidate(registry: Registry, candidate: Candidate, wf: WalkForward, data: Dataset, market: str,
                   now: datetime, report: str | None = None) -> Entry:
    """Write a new candidate's files and add it to the registry."""
    version = registry.next_version(market, now)
    folder = registry.root / "models" / version
    folder.mkdir(parents=True, exist_ok=False)
    model = candidate.model
    if isinstance(model, GBM):
        assert model.booster is not None
        (folder / "model.txt").write_text(model.booster.model_to_string(), encoding="utf-8")
        inputs = list(model.inputs)
    else:
        (folder / "model.json").write_text(json.dumps(model.to_dict(), indent=2) + "\n", encoding="utf-8")
        inputs = list(model.inputs)
    (folder / "calibration.json").write_text(json.dumps(candidate.calibrator.to_dict(), indent=2) + "\n",
                                             encoding="utf-8")
    (folder / "baselines.json").write_text(json.dumps({k: v.to_dict() for k, v in candidate.baselines.items()},
                                                      indent=2) + "\n", encoding="utf-8")
    trained = data.seasons_in(candidate.windows.train)
    entry = Entry(
        version=version, market=market, learner=candidate.learner, status="candidate",
        created_utc=now.isoformat(timespec="seconds"), feature_version=data.feature_version, inputs=inputs,
        trained_seasons=[min(candidate.windows.train), max(candidate.windows.train)],
        trained_through=str(trained.dates.max()), tuned_on=candidate.windows.tune,
        calibrated_on=candidate.windows.tune, setting=dict(candidate.tuned.setting),
        calibration=candidate.calibrator.describe(), walk_forward=walk_forward_summary(wf), report=report,
    )
    entry.note(now, "trained", f"{entry.learner}, trained on {entry.trained_seasons[0]}-{entry.trained_seasons[1]}")
    registry.entries.append(entry)
    registry.save()
    return entry


def load_model(registry: Registry, entry: Entry) -> SavedModel:
    folder = registry.root / entry.folder
    try:
        if entry.learner == "lightgbm":
            booster = lgb.Booster(model_str=(folder / "model.txt").read_text(encoding="utf-8"))
            model: GBM | SmallLogistic = GBM(dict(entry.setting), list(entry.inputs), booster)
        else:
            loaded = baseline_from_dict(json.loads((folder / "model.json").read_text(encoding="utf-8")))
            assert isinstance(loaded, SmallLogistic)
            model = loaded
        calibrator = Calibrator.from_dict(json.loads((folder / "calibration.json").read_text(encoding="utf-8")))
        baselines = {k: baseline_from_dict(v) for k, v in
                     json.loads((folder / "baselines.json").read_text(encoding="utf-8")).items()}
    except (OSError, ValueError, KeyError) as err:
        raise RegistryError(f"Model {entry.version}'s files in {entry.folder} can't be read ({err}). Get them back "
                            f"with 'git checkout {entry.folder}'.") from err
    return SavedModel(entry, model, calibrator, baselines)


# ---------------------------------------------------------------- promotion and rollback


def paper_test_running(settings: Any, today: date) -> bool:
    start = settings.paper_test.start_date
    if not start:
        return False
    first = date.fromisoformat(start)
    return first <= today < first + timedelta(weeks=settings.paper_test.weeks)


@dataclass(frozen=True)
class ChallengerCheck:
    """A challenger against the live model's logged 3 PM chances on the same finished games."""

    games: int
    live_loss: float
    challenger_loss: float
    needed: int
    trained_before: bool  # the challenger never trained on these games

    @property
    def won(self) -> bool:
        return self.games >= self.needed and self.trained_before and self.challenger_loss < self.live_loss

    def summary(self) -> str:
        return (f"on the latest {self.games:,} finished games, the challenger's log loss is {self.challenger_loss:.4f} "
                f"against the live model's logged {self.live_loss:.4f}")


def challenger_check(outcomes: dict[str, float], logged: dict[str, float], challenger: dict[str, float],
                     dates: dict[str, date], trained_through: date, needed: int) -> ChallengerCheck:
    """Compare on the latest `needed` finished games that have both a logged and a challenger chance."""
    games = sorted((g for g in logged if g in outcomes and g in challenger), key=lambda g: (dates[g], g))[-needed:]
    if not games:
        return ChallengerCheck(0, float("nan"), float("nan"), needed, False)
    y = np.array([outcomes[g] for g in games])
    return ChallengerCheck(
        games=len(games), live_loss=log_loss(y, np.array([logged[g] for g in games])),
        challenger_loss=log_loss(y, np.array([challenger[g] for g in games])), needed=needed,
        trained_before=trained_through < min(dates[g] for g in games),
    )


def promote(registry: Registry, version: str, settings: Any, today: date, now: datetime,
            check: ChallengerCheck | None = None) -> str:
    """Make a candidate the live model, if the Brief allows it now. Returns what happened, in plain words."""
    entry = registry.get(version)
    if entry.status == "live":
        return f"{version} is already the live {entry.market} model."
    if entry.status != "candidate":
        raise RegistryError(f"{version} is {entry.status}. Only a candidate can be promoted; to go back to the model "
                            "before the live one, use python manage.py rollback.")
    current = registry.live(entry.market)
    if current is not None and paper_test_running(settings, today):
        raise RegistryError(
            f"The paper test runs from {settings.paper_test.start_date} for {settings.paper_test.weeks} weeks, and the "
            f"model is frozen until it ends ({current.version} stays live). The Brief: a changed model needs a fresh "
            "paper test.")
    if current is not None and settings.project.mode == "live" and (check is None or not check.won):
        why = "no comparison could be made" if check is None or not check.games else check.summary()
        if check is not None and check.games and check.games < check.needed:
            why += f" (needs {check.needed:,} games)"
        if check is not None and check.games and not check.trained_before:
            why += "; the challenger trained on some of those games"
        raise RegistryError(f"{version} isn't promoted: {why}. In live mode a challenger must beat the live "
                            "model's logged 3 PM chances on the latest games it never trained on.")
    message = f"{version} is now the live {entry.market} model."
    if current is not None:
        current.status = "retired"
        current.note(now, "retired", f"replaced by {version}")
        if settings.project.mode == "paper":
            message += (" A changed model starts a fresh paper test: set paper_test.start_date in "
                        "config/settings.toml to its first day.")
        elif check is not None:
            message += f" It won: {check.summary()}."
    entry.status = "live"
    entry.note(now, "promoted", f"replacing {current.version}" if current else "the first live model")
    registry.save()
    return message


def rollback(registry: Registry, market: str, settings: Any, today: date, now: datetime) -> str:
    """Make the model that was live before the current one live again."""
    current = registry.live(market)
    if current is None:
        raise RegistryError(f"There's no live {market} model to roll back from.")
    earlier = [e for e in registry.entries if e.market == market and e.status == "retired"
               and any(ev["event"] == "promoted" for ev in e.events)]
    if not earlier:
        raise RegistryError(f"{current.version} is the only {market} model that has been live: nothing to roll "
                            "back to.")
    previous = max(earlier, key=lambda e: max(ev["at"] for ev in e.events if ev["event"] in ("promoted", "retired")))
    current.status = "retired"
    current.note(now, "rolled back", f"{previous.version} is live again")
    previous.status = "live"
    previous.note(now, "promoted", f"rollback from {current.version}")
    registry.save()
    message = f"Rolled back: {previous.version} is the live {market} model again; {current.version} is retired."
    if paper_test_running(settings, today):
        message += (" This changes the model during the paper test, so the test starts again: set "
                    "paper_test.start_date in config/settings.toml to today.")
    return message
