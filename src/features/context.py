"""Context: when in the season, what kind of game, and which rules were in force.

- Season timing: days since the season's first game, and early (the first 45 days), late
  (from September, and the postseason) or mid season (settings features.early_season_days
  and features.late_season_month).
- The game: postseason or not, game 1 or 2 of a doubleheader, day or night, and the
  scheduled innings (7 in the 2020 and 2021 doubleheaders).
- Rule-change eras: the 2020 short season, the extra-innings runner (from 2020), the
  designated hitter (every game from 2022, the universal DH; before that only some), the
  2023 pitch clock with shift limits and bigger bases, and the 2026 ball-strike challenges.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from src.features.spec import Feature
from src.features.timeline import GameInfo, GameResult, Values

SCHEDULE = "The schedule is known in advance."
RULES = "The rules in force are known before the season."
PITCH_CLOCK_SEASON = 2023  # pitch clock, shift limits and bigger bases
ABS_CHALLENGE_SEASON = 2026  # the automated ball-strike challenge system
SHORT_SEASON = 2020  # 60 games, no fans

FEATURES = [
    Feature("season_day", "Days since the season's first game.", SCHEDULE, "It's day {value} of the season", "days"),
    Feature("season_part", "0 early (a season's first 45 days), 1 mid, 2 late (September on, and the postseason).",
            SCHEDULE, "It's late in the season", "number"),
    Feature("postseason", "1 for a postseason game.", SCHEDULE, "It's a postseason game", "flag"),
    Feature("doubleheader_game", "0 for a single game; 1 or 2 for the first or second game of a doubleheader.",
            SCHEDULE, "It's game {value} of a doubleheader", "count"),
    Feature("day_game", "1 for a day game, 0 for a night game.", SCHEDULE, "It's a day game", "flag"),
    Feature("scheduled_innings", "Innings scheduled: 9, or 7 in the 2020 and 2021 doubleheaders.", SCHEDULE,
            "It's scheduled for {value} innings", "count"),
    Feature("short_season_2020", "1 in 2020, the 60-game season without fans.", RULES, "It's the 2020 short season",
            "flag"),
    Feature("extra_runner", "1 when extra innings start with a runner on second base (from 2020).", RULES,
            "Extra innings would start with a runner on second", "flag"),
    Feature("uses_dh", "1 when both teams use a designated hitter (every game from 2022).", RULES,
            "Both teams use a designated hitter", "flag"),
    Feature("pitch_clock_era", "1 from 2023: the pitch clock, limits on infield shifts and bigger bases.", RULES,
            "It's the pitch-clock era", "flag"),
    Feature("abs_challenge_era", "1 from 2026: teams can challenge ball and strike calls.", RULES,
            "Ball and strike calls can be challenged", "flag"),
]


class Context:
    """The context feature group."""

    def __init__(self, settings: Any) -> None:
        self.early_days = settings.features.early_season_days
        self.late_month = settings.features.late_season_month
        self.first_day: dict[int, date] = {}  # season -> the first day a game of it was played

    def values(self, game: GameInfo) -> Values:
        first = min(self.first_day.get(game.season, game.us_date), game.us_date)
        day_number = (game.us_date - first).days
        postseason = game.game_type != "R"
        if postseason or game.us_date.month >= self.late_month:
            part = 2.0
        elif day_number < self.early_days:
            part = 0.0
        else:
            part = 1.0
        return {
            "season_day": float(day_number),
            "season_part": part,
            "postseason": float(postseason),
            "doubleheader_game": float(game.game_number),
            "day_game": None if game.day_night not in ("day", "night") else float(game.day_night == "day"),
            "scheduled_innings": float(game.scheduled_innings),
            "short_season_2020": float(game.season == SHORT_SEASON),
            "extra_runner": float(game.extra_runner_rule),
            "uses_dh": float(game.uses_dh),
            "pitch_clock_era": float(game.season >= PITCH_CLOCK_SEASON),
            "abs_challenge_era": float(game.season >= ABS_CHALLENGE_SEASON),
        }

    def add(self, result: GameResult) -> None:
        season, day = result.info.season, result.info.us_date
        if season not in self.first_day or day < self.first_day[season]:
            self.first_day[season] = day
