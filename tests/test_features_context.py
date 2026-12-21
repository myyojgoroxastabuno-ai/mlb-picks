"""Tests for src/features/context.py: season timing, the kind of game and rule-change eras."""

from __future__ import annotations

from datetime import date

from src.config import Config
from src.features.context import FEATURES, Context
from src.features.spec import columns
from src.features.timeline import GameInfo, GameResult, Values, walk
from tests.features_helpers import info, result


def run(config: Config, results: list[GameResult], targets: list[GameInfo]) -> dict[str, Values]:
    rows = walk(results, [*(r.info for r in results), *targets], [Context(config.settings)])
    return {g.game_id: v for g, v in rows}


def test_every_feature_is_made(config: Config) -> None:
    assert sorted(run(config, [], [info("T", date(2024, 5, 1))])["T"]) == sorted(columns(FEATURES))


def test_season_timing(config: Config) -> None:
    opener = result(info("O", date(2024, 3, 28)), 1, 2)
    values = run(config, [opener], [info("EARLY", date(2024, 4, 20)), info("MID", date(2024, 7, 4)),
                                    info("LATE", date(2024, 9, 2)), info("POST", date(2024, 10, 8), game_type="D")])
    assert values["O"]["season_day"] == 0 and values["O"]["season_part"] == 0
    assert values["EARLY"]["season_day"] == 23 and values["EARLY"]["season_part"] == 0
    assert values["MID"]["season_part"] == 1
    assert values["LATE"]["season_part"] == 2 and values["POST"]["season_part"] == 2
    assert values["POST"]["postseason"] == 1 and values["MID"]["postseason"] == 0


def test_the_game_and_its_era(config: Config) -> None:
    values = run(config, [], [
        info("DH", date(2020, 8, 1), game_number=2, scheduled_innings=7, day_night="day", extra_runner_rule=True),
        info("OLD", date(2019, 6, 1), uses_dh=False, day_night=None),
        info("NOW", date(2026, 6, 1), extra_runner_rule=True)])
    dh, old, now = values["DH"], values["OLD"], values["NOW"]
    assert (dh["doubleheader_game"], dh["scheduled_innings"], dh["day_game"]) == (2, 7, 1)
    assert dh["short_season_2020"] == 1 and dh["extra_runner"] == 1 and dh["pitch_clock_era"] == 0
    assert old["uses_dh"] == 0 and old["day_game"] is None and old["short_season_2020"] == 0
    assert now["pitch_clock_era"] == 1 and now["abs_challenge_era"] == 1 and now["day_game"] == 0
