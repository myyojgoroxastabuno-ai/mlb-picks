"""Walk-forward training: every season is predicted only by models that never saw it.

For each test season S from 2019 to 2025 (2020 is shown but not counted):

    tune       train each grid setting on 2016 .. S-2, predict S-1, keep the setting with
               the lowest log loss on S-1 (the last season of the training window)
    calibrate  fit the sigmoid on those S-1 predictions of the chosen setting
    train      the chosen setting on 2016 .. S-1, so S-1 now counts most
    test       predict S once, calibrate, and score it next to the baselines

Games are never shuffled: every window is whole seasons, in order. The candidate model
for live picks repeats the same steps with S = 2026 and no test: tuned and calibrated on
2025, trained on 2016 to 2025. Nothing here reads 2026: the dataset refuses it (see
dataset.py), and `windows()` checks every range again before any model sees it.

Both LightGBM and the logistic regression go through exactly the same steps; LightGBM
is kept only if its walk-forward log loss is lower (the Brief).
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

import lightgbm as lgb
import numpy as np

from src.features.build import ALL_FEATURES
from src.model.baselines import (
    LABELS,
    HomeRate,
    SmallLogistic,
    fit_baselines,
    logistic_challenger,
    season_weights,
)
from src.model.calibrate import Calibrator, fit_calibrator
from src.model.dataset import MONEYLINE, Dataset
from src.model.metrics import Gain, log_loss, log_losses, paired_bootstrap

LEARNERS = ("lightgbm", "logistic")
GRID_KEYS = ("num_leaves", "rounds", "min_data_in_leaf", "lambda_l2")


class LeakError(RuntimeError):
    """A training or tuning range touched the season it was meant to predict. This is a bug."""


# ---------------------------------------------------------------- date ranges


@dataclass(frozen=True)
class Windows:
    """The seasons each step may use when predicting one season."""

    target: int  # the season to predict
    tune_train: tuple[int, ...]  # train each grid setting on these ...
    tune: int  # ... and score it on this one (also where calibration is fitted)
    train: tuple[int, ...]  # the chosen setting is then trained on these


def windows(target: int, first: int, exam: int) -> Windows:
    """The ranges for predicting `target`, checked: nothing on or after `target`, and never the exam season."""
    tune = target - 1
    w = Windows(target, tuple(range(first, tune)), tune, tuple(range(first, target)))
    used = {*w.tune_train, w.tune, *w.train}
    if not w.tune_train:
        raise LeakError(f"No seasons to train on before {tune}: model.first_train_season is {first}.")
    if max(used) >= target or (exam in used and target <= exam):
        raise LeakError(f"Predicting {target} would use {sorted(used)}: a range reaches the season itself or {exam}.")
    if w.tune in w.tune_train:
        raise LeakError(f"Tuning season {tune} is also in its own tuning window.")
    return w


def _only(data: Dataset, seasons: Iterable[int], before: int) -> Dataset:
    """The rows of these seasons, refusing any season on or after `before`."""
    seasons = tuple(seasons)
    if any(s >= before for s in seasons):
        raise LeakError(f"Asked for {seasons} to predict {before}.")
    part = data.seasons_in(seasons)
    if len(part) and part.seasons.max() >= before:
        raise LeakError(f"Rows from {part.seasons.max()} reached a model predicting {before}.")
    return part


# ---------------------------------------------------------------- LightGBM


def side_families(market: str = MONEYLINE) -> list[str]:
    """Features made once per team, by family name (sp_game_score ...), for the home-minus-away inputs."""
    return [f.name.removeprefix("{side}_") for f in ALL_FEATURES if f.per_side and market in f.markets]


def model_inputs(columns: Sequence[str], market: str = MONEYLINE) -> list[str]:
    """LightGBM's inputs: every feature column, plus home minus away for each per-team feature.

    A tree splits on one number at a time, so the gap between the two starters or the two
    bullpens, the thing that decides most games, is given to it directly.
    """
    return [*columns, *[f"diff_{family}" for family in side_families(market)]]


def design(data: Dataset, inputs: Sequence[str]) -> np.ndarray:
    """The input matrix: feature columns as stored, diff_ columns made from them."""
    out = np.empty((len(data), len(inputs)))
    for i, name in enumerate(inputs):
        if name.startswith("diff_"):
            family = name.removeprefix("diff_")
            out[:, i] = data.col(f"home_{family}") - data.col(f"away_{family}")
        else:
            out[:, i] = data.col(name)
    return out


def lightgbm_grid(settings: Any) -> list[dict[str, Any]]:
    g = settings.model.lightgbm
    return [dict(zip(GRID_KEYS, values, strict=True))
            for values in itertools.product(g.num_leaves, g.rounds, g.min_data_in_leaf, g.lambda_l2)]


def logistic_grid(settings: Any) -> list[dict[str, Any]]:
    return [{"penalty": float(p)} for p in settings.model.logistic.penalties]


def lightgbm_params(settings: Any, setting: dict[str, Any]) -> dict[str, Any]:
    g = settings.model.lightgbm
    return {
        "objective": "binary", "learning_rate": g.learning_rate, "num_leaves": int(setting["num_leaves"]),
        "min_data_in_leaf": int(setting["min_data_in_leaf"]), "lambda_l2": float(setting["lambda_l2"]),
        "feature_fraction": g.feature_fraction, "bagging_fraction": g.bagging_fraction, "bagging_freq": 1,
        "seed": settings.model.seed, "deterministic": True, "force_row_wise": True, "verbose": -1,
    }


@dataclass
class GBM:
    """A LightGBM model on the inputs above. Saved as LightGBM's own text file, which predicts exactly."""

    setting: dict[str, Any]
    inputs: list[str]
    booster: lgb.Booster | None = None
    kind: str = "lightgbm"

    def fit(self, data: Dataset, weights: np.ndarray, settings: Any) -> GBM:
        self.booster = train_booster(data, weights, settings, self.setting, self.inputs, self.setting["rounds"])
        return self

    def predict(self, data: Dataset) -> np.ndarray:
        assert self.booster is not None
        return self.booster.predict(design(data, self.inputs))

    def contributions(self, data: Dataset) -> np.ndarray:
        """Each input's push on each game in log-odds toward the home team (LightGBM's SHAP values).

        The last column is the starting point every game shares; the row adds up to the raw log-odds.
        """
        assert self.booster is not None
        return self.booster.predict(design(data, self.inputs), pred_contrib=True)

    def importance(self, top: int = 15) -> list[tuple[str, float]]:
        """The inputs that improved the fit most (total gain), as shares of the whole."""
        assert self.booster is not None
        gains = self.booster.feature_importance("gain")
        total = gains.sum() or 1.0
        order = np.argsort(-gains)[:top]
        return [(self.inputs[i], float(gains[i] / total)) for i in order if gains[i] > 0]

    def describe(self) -> str:
        s = self.setting
        return (f"LightGBM: {s['rounds']} trees of up to {s['num_leaves']} end points, at least "
                f"{s['min_data_in_leaf']} games behind each, L2 hold-back {s['lambda_l2']:g}.")


def train_booster(data: Dataset, weights: np.ndarray, settings: Any, setting: dict[str, Any], inputs: Sequence[str],
                  rounds: int) -> lgb.Booster:
    train_set = lgb.Dataset(design(data, inputs), data.home_win, weight=weights, feature_name=list(inputs),
                            free_raw_data=True)
    return lgb.train(lightgbm_params(settings, setting), train_set, num_boost_round=int(rounds))


# ---------------------------------------------------------------- tuning


@dataclass
class Tuned:
    """What tuning found for one learner and one target season."""

    learner: str
    setting: dict[str, Any]
    losses: list[tuple[dict[str, Any], float]]  # every grid setting's log loss on the tuning season
    tune_chances: np.ndarray  # the chosen setting's raw chances for the tuning season
    calibrator: Calibrator


class Trainer:
    """Runs the steps for any target season, remembering LightGBM fits so a window is never fitted twice.

    The tuning fits for season S+1 train on the same seasons as the final fit for S, so the
    cache reuses them. A model trained for 750 trees and cut at 250 is exactly the 250-tree
    model (checked in the tests), so each window needs one fit per setting, not two.
    """

    def __init__(self, data: Dataset, settings: Any, market: str = MONEYLINE):
        self.data = data
        self.settings = settings
        self.inputs = model_inputs(data.columns, market)
        self.first = settings.model.first_train_season
        self.exam = settings.success.final_exam_season
        self.decay = settings.model.season_decay
        self._boosters: dict[tuple[tuple[int, ...], tuple[Any, ...]], lgb.Booster] = {}
        self.seen: list[tuple[str, int, tuple[int, ...]]] = []  # (what, target, seasons) for the leak tests

    def _train_rows(self, seasons: tuple[int, ...], target: int, what: str) -> tuple[Dataset, np.ndarray]:
        part = _only(self.data, seasons, target)
        self.seen.append((what, target, tuple(sorted(set(part.seasons.tolist())))))
        return part, season_weights(part.seasons, max(seasons), self.decay)

    def _booster(self, seasons: tuple[int, ...], target: int, setting: dict[str, Any]) -> lgb.Booster:
        """A LightGBM fit with the grid's most trees for this setting's other values."""
        others = tuple(setting[k] for k in GRID_KEYS if k != "rounds")
        key = (seasons, others)
        if key not in self._boosters:
            part, weights = self._train_rows(seasons, target, "lightgbm")
            most = max(self.settings.model.lightgbm.rounds)
            self._boosters[key] = train_booster(part, weights, self.settings, setting, self.inputs, most)
        return self._boosters[key]

    def gbm(self, seasons: tuple[int, ...], target: int, setting: dict[str, Any]) -> GBM:
        booster = self._booster(seasons, target, setting)
        cut = lgb.Booster(model_str=booster.model_to_string(num_iteration=int(setting["rounds"])))
        return GBM(dict(setting), list(self.inputs), cut)

    def logistic(self, seasons: tuple[int, ...], target: int, setting: dict[str, Any]) -> SmallLogistic:
        part, weights = self._train_rows(seasons, target, "logistic")
        return logistic_challenger(setting["penalty"]).fit(part, weights)

    def fit(self, learner: str, seasons: tuple[int, ...], target: int, setting: dict[str, Any]) -> GBM | SmallLogistic:
        return self.gbm(seasons, target, setting) if learner == "lightgbm" else self.logistic(seasons, target, setting)

    def tune(self, learner: str, w: Windows) -> Tuned:
        tune_rows = _only(self.data, (w.tune,), w.target)
        self.seen.append((f"{learner} tuning", w.target, (w.tune,)))
        grid = lightgbm_grid(self.settings) if learner == "lightgbm" else logistic_grid(self.settings)
        losses, best, best_chances = [], None, None
        for setting in grid:
            chances = self.fit(learner, w.tune_train, w.target, setting).predict(tune_rows)
            loss = log_loss(tune_rows.home_win, chances)
            losses.append((setting, loss))
            if best is None or loss < best[1]:
                best, best_chances = (setting, loss), chances
        assert best is not None and best_chances is not None
        calibrator = fit_calibrator(self.settings.model.calibration, best_chances, tune_rows.home_win)
        return Tuned(learner, dict(best[0]), losses, best_chances, calibrator)

    def baselines(self, w: Windows) -> dict[str, HomeRate | SmallLogistic]:
        part, weights = self._train_rows(w.train, w.target, "baselines")
        return fit_baselines(part, weights)


# ---------------------------------------------------------------- walk-forward


@dataclass
class SeasonRun:
    """One test season: every model's chances for its games, made without seeing it."""

    season: int
    counted: bool
    test: Dataset
    chances: dict[str, np.ndarray]  # calibrated chances by model, plus the baselines and the market (NaN = no odds)
    raw: dict[str, np.ndarray]  # lightgbm and logistic before calibration
    tuned: dict[str, Tuned]


@dataclass
class Criterion2:
    """Success criterion 2 (moneyline): beat Elo with a starting-pitcher adjustment."""

    gain: Gain  # pooled over the counted seasons
    seasons_won: int
    seasons: int
    needed: int

    @property
    def passed(self) -> bool:
        return self.gain.clearly_better and self.seasons_won >= self.needed


@dataclass
class WalkForward:
    runs: list[SeasonRun]
    winner: str
    pooled: dict[str, float]  # log loss over the counted seasons, by model
    criterion2: Criterion2
    settings_used: dict[str, Any] = field(default_factory=dict)

    @property
    def counted(self) -> list[SeasonRun]:
        return [r for r in self.runs if r.counted]

    def stacked(self, name: str, counted_only: bool = True) -> tuple[np.ndarray, np.ndarray]:
        runs = self.counted if counted_only else self.runs
        return (np.concatenate([r.test.home_win for r in runs]), np.concatenate([r.chances[name] for r in runs]))


MarketReader = Callable[[Sequence[int], str], dict[str, float]]


def run_season(trainer: Trainer, season: int, counted: bool, market: MarketReader | None = None) -> SeasonRun:
    w = windows(season, trainer.first, trainer.exam)
    test = _only(trainer.data, (season,), season + 1)  # the season itself, read only to predict and score it
    chances: dict[str, np.ndarray] = {}
    raw: dict[str, np.ndarray] = {}
    tuned: dict[str, Tuned] = {}
    for learner in LEARNERS:
        t = trainer.tune(learner, w)
        model = trainer.fit(learner, w.train, w.target, t.setting)
        raw[learner] = model.predict(test)
        chances[learner] = t.calibrator.apply(raw[learner])
        tuned[learner] = t
    for name, baseline in trainer.baselines(w).items():
        chances[name] = baseline.predict(test)
    if market is not None:
        for name, moment in (("market", "3pm"), ("market_close", "closing")):
            found = market([season], moment)
            chances[name] = np.array([found.get(g, np.nan) for g in test.game_ids])
    return SeasonRun(season, counted, test, chances, raw, tuned)


def criterion2(runs: Sequence[SeasonRun], model: str, settings: Any) -> Criterion2:
    counted = [r for r in runs if r.counted]
    y = np.concatenate([r.test.home_win for r in counted])
    ours = np.concatenate([log_losses(r.test.home_win, r.chances[model]) for r in counted])
    elo = np.concatenate([log_losses(r.test.home_win, r.chances["elo_sp"]) for r in counted])
    gain = paired_bootstrap(ours, elo, settings.success.confidence_level, seed=settings.model.seed)
    won = sum(log_loss(r.test.home_win, r.chances[model]) < log_loss(r.test.home_win, r.chances["elo_sp"])
              for r in counted)
    assert len(y) == gain.games
    return Criterion2(gain, won, len(counted), settings.success.min_seasons_won)


def walk_forward(data: Dataset, settings: Any, market: MarketReader | None = None,
                 progress: Callable[[str], None] | None = None, trainer: Trainer | None = None) -> WalkForward:
    """Every season from the first to the last development season, each predicted without seeing it."""
    dev = sorted(settings.success.dev_seasons)
    trainer = trainer or Trainer(data, settings)
    runs = []
    for season in range(dev[0], dev[-1] + 1):
        if progress:
            progress(f"Walk-forward: predicting {season} with models trained on {trainer.first}-{season - 1}")
        runs.append(run_season(trainer, season, season in dev, market))
    pooled = {}
    for name in runs[0].chances:
        y = np.concatenate([r.test.home_win for r in runs if r.counted])
        p = np.concatenate([r.chances[name] for r in runs if r.counted])
        has = ~np.isnan(p)
        pooled[name] = log_loss(y[has], p[has]) if has.any() else float("nan")
    winner = "lightgbm" if pooled["lightgbm"] < pooled["logistic"] else "logistic"
    return WalkForward(runs, winner, pooled, criterion2(runs, winner, settings))


# ---------------------------------------------------------------- the candidate model


@dataclass
class Candidate:
    """The model for live picks: tuned and calibrated on the last development season, trained through it."""

    learner: str
    model: GBM | SmallLogistic
    calibrator: Calibrator
    baselines: dict[str, HomeRate | SmallLogistic]
    windows: Windows
    tuned: Tuned

    def chances(self, data: Dataset) -> np.ndarray:
        return self.calibrator.apply(self.model.predict(data))


def train_candidate(trainer: Trainer, learner: str) -> Candidate:
    """The same steps as a walk-forward season, for the final-exam season, without reading it."""
    w = windows(trainer.exam, trainer.first, trainer.exam)
    t = trainer.tune(learner, w)
    model = trainer.fit(learner, w.train, w.target, t.setting)
    return Candidate(learner, model, t.calibrator, trainer.baselines(w), w, t)


def label(name: str) -> str:
    return LABELS.get(name, name)
