"""Made-up games for the Phase 5 tests: a model, a market and results with a known relationship."""

from __future__ import annotations

import csv
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from src.betting.blend import Games
from src.data.tables import OddsLine
from src.model.calibrate import logistic
from src.model.registry import Entry, Registry
from tests.helpers import game_row, save_games

CODES = ["ANA", "ARI", "ATL", "BAL", "BOS", "CHA", "CHN", "CIN", "CLE", "COL", "DET", "HOU", "KCA", "LAN", "MIA",
         "MIL", "MIN", "NYA", "NYN", "OAK", "PHI", "PIT", "SDN", "SEA", "SFN", "SLN", "TBA", "TEX", "TOR", "WAS"]
TEAM_IDS = list(range(108, 138))  # made-up MLB team numbers, one per code
VERSION = "ml-20261221-1"


def fake_games(n: int = 6000, weights: tuple[float, float, float] = (0.05, 1.0, 0.4), seed: int = 7,
               seasons: tuple[int, ...] = (2024, 2025), per_day: int = 15, close_drift: float = 0.0,
               start: str = "04-01") -> Games:
    """Games whose outcomes follow a known blend. The model is a noisy view of the market plus its own news;
    close_drift moves the closing price toward the model (a model the market later agrees with)."""
    rng = np.random.default_rng(seed)
    market_logit = rng.normal(0.08, 0.45, n)
    news = rng.normal(0, 0.25, n)
    model_logit = 0.8 * market_logit + news
    true = logistic(weights[0] + weights[1] * market_logit + weights[2] * model_logit)
    y = (rng.random(n) < true).astype(float)
    per_season = n // len(seasons)
    season = np.array([seasons[min(i // per_season, len(seasons) - 1)] for i in range(n)])
    index_in_season = np.array([i - min(i // per_season, len(seasons) - 1) * per_season for i in range(n)])
    dates = (np.array([f"{s}-{start}" for s in season], dtype="datetime64[D]")
             + (index_in_season // per_day).astype("timedelta64[D]"))
    slot = index_in_season % per_day
    ids = [f"{CODES[slot[i] * 2 % 30]}{str(dates[i]).replace('-', '')}{slot[i] // 15}" for i in range(n)]
    pitch = np.array([np.datetime64(f"{dates[i]}T23:00:00") + np.timedelta64(int(slot[i]) * 5, "m")
                      for i in range(n)], dtype="datetime64[s]")
    market = logistic(market_logit)
    close = logistic(market_logit + close_drift * (model_logit - market_logit) + rng.normal(0, 0.05, n))
    return Games(game_ids=ids, seasons=season, dates=dates, y=y, model=logistic(model_logit),
                 counted=np.ones(n, dtype=bool), market=market, market_close=close, home_price=1 / market,
                 away_price=1 / (1 - market), first_pitch=pitch)


def teams_of(game_id: str) -> tuple[int, int]:
    """The made-up away and home team numbers of a fake game: home from its code, away the next code along."""
    home = CODES.index(game_id[:3])
    return TEAM_IDS[(home + 1) % 30], TEAM_IDS[home]


def store_history(engine: Engine, games: Games, style: str = "free") -> None:
    """Store the games, and their odds: style "free" like the free 2025 set (fair consensus at the opening and the
    close), or "api" like the paid month (three books with a margin at 3 PM, and a consensus close)."""
    for season in sorted(set(games.seasons.tolist())):
        rows = []
        for i in np.flatnonzero(games.seasons == season):
            away, home = teams_of(games.game_ids[i])
            pitch = datetime.fromisoformat(str(games.first_pitch[i])).replace(tzinfo=UTC)
            rows.append(game_row(games.game_ids[i], date.fromisoformat(str(games.dates[i])), away_team_id=away,
                                 home_team_id=home, first_pitch_utc=pitch, home_runs=4 if games.y[i] else 2,
                                 away_runs=3))
        save_games(engine, int(season), rows)
    lines = []
    for i, game_id in enumerate(games.game_ids):
        if np.isnan(games.market[i]):
            continue
        away, home = teams_of(game_id)
        base = {"source": "free_2025" if style == "free" else "odds_api", "event_id": f"e{i}",
                "season": int(games.seasons[i]), "us_date": date.fromisoformat(str(games.dates[i])),
                "home_team": game_id[:3], "away_team": "x", "game_id": game_id, "market": "moneyline"}
        chances = {"opening" if style == "free" else "3pm": games.market[i]}
        if not np.isnan(games.market_close[i]):
            chances["closing"] = games.market_close[i]
        for kind, p in chances.items():
            books = [("consensus", 1.0)] if style == "free" or kind == "closing" else \
                [("pinnacle", 1.02), ("draftkings", 1.045), ("fanduel", 1.04)]
            for book, overround in books:
                for outcome, team, chance in (("home", home, p), ("away", away, 1 - p)):
                    lines.append(OddsLine(**base, outcome=outcome, team_id=team, book=book,
                                          price=round(1 / (chance * overround), 4), fair=overround == 1.0, kind=kind))
    with Session(engine) as session, session.begin():
        session.add_all(lines)


def fake_entry(version: str = VERSION, learner: str = "logistic") -> Entry:
    return Entry(version=version, market="moneyline", learner=learner, status="candidate",
                 created_utc="2026-12-21T10:00:00+00:00", feature_version="testversion1", inputs=["elo"],
                 trained_seasons=[2016, 2025], trained_through="2025-11-01", tuned_on=2025, calibrated_on=2025,
                 setting={"penalty": 10.0}, calibration="none", walk_forward={})


def write_model(root: Path, games: Games, version: str = VERSION, learner: str = "logistic") -> Registry:
    """A registry with one saved model whose walk-forward file holds these games' model chances."""
    registry = Registry(root)
    entry = fake_entry(version, learner)
    registry.entries.append(entry)
    registry.save()
    folder = root / entry.folder
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "walk_forward.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["game_id", "season", "us_date", "counted", "home_win", learner])
        for i, game_id in enumerate(games.game_ids):
            writer.writerow([game_id, int(games.seasons[i]), str(games.dates[i]), int(games.counted[i]),
                             int(games.y[i]), f"{games.model[i]:.6f}"])
    return registry


def day(text: str) -> date:
    return date.fromisoformat(text)


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def days(start: str, count: int) -> list[date]:
    first = day(start)
    return [first + timedelta(days=n) for n in range(count)]
