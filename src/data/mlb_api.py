"""The MLB Stats API: schedules, game IDs, teams, ballparks, players and box scores.

A small, polite client. Every call goes through a Fetcher (src/data/fetch.py): a pause
between calls, a few retries and a disk cache in data/raw/mlb/, so the same question is
never asked twice. MLB allows individual, non-commercial, non-bulk use, so history asks
for one schedule per season, and box scores only for this season's games and the parity
test's 20 games.

convert_game() turns one game's box score and line score into the same rows that
Retrosheet's files give (see src/data/tables.py), so history and live data share one
format. A few things only Retrosheet knows stay empty for MLB's games: Retrosheet's
player and ballpark codes, double plays turned, and whether the home team batted first.

    api = MlbApi.from_config(config)
    games = api.season_schedule(2026, today)
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Any

from src.config import Config
from src.data.fetch import Fetcher, FetchError, Transport
from src.data.tables import BATTING_STATS, PITCHING_STATS, GameRows
from src.data.teams import TeamCodes
from src.timeutil import UTC

GAME_TYPES = ("R", "F", "D", "L", "W")  # regular season and the four postseason rounds
SEASON_START = (2, 1)  # schedules are asked for from February 1 ...
SEASON_END = (11, 30)  # ... to November 30, which covers every regular season and postseason
LIVE_CACHE_HOURS = 6.0  # a schedule that can still change is asked for again after this long
PEOPLE_PER_CALL = 100

# MLB's box score names -> our columns
BATTING_KEYS = {
    "plateAppearances": "pa", "atBats": "ab", "runs": "r", "hits": "h", "doubles": "doubles", "triples": "triples",
    "homeRuns": "hr", "rbi": "rbi", "sacBunts": "sh", "sacFlies": "sf", "hitByPitch": "hbp", "baseOnBalls": "bb",
    "intentionalWalks": "ibb", "strikeOuts": "k", "stolenBases": "sb", "caughtStealing": "cs",
    "groundIntoDoublePlay": "gdp", "catchersInterference": "xi",
}
PITCHING_KEYS = {
    "outs": "outs", "battersFaced": "bf", "hits": "h", "doubles": "doubles", "triples": "triples",
    "homeRuns": "hr", "runs": "r", "earnedRuns": "er", "baseOnBalls": "bb", "intentionalWalks": "ibb",
    "strikeOuts": "k", "hitBatsmen": "hbp", "wildPitches": "wp", "balks": "bk", "sacBunts": "sh", "sacFlies": "sf",
}
TEAM_BATTING_KEYS = {
    "plateAppearances": "b_pa", "atBats": "b_ab", "hits": "b_h", "doubles": "b_doubles", "triples": "b_triples",
    "homeRuns": "b_hr", "baseOnBalls": "b_bb", "intentionalWalks": "b_ibb", "hitByPitch": "b_hbp",
    "strikeOuts": "b_k", "stolenBases": "b_sb", "caughtStealing": "b_cs", "sacBunts": "b_sh", "sacFlies": "b_sf",
    "groundIntoDoublePlay": "b_gdp",
}
TEAM_PITCHING_KEYS = {
    "outs": "p_outs", "battersFaced": "p_bf", "hits": "p_h", "homeRuns": "p_hr", "runs": "p_r",
    "earnedRuns": "p_er", "baseOnBalls": "p_bb", "strikeOuts": "p_k", "hitBatsmen": "p_hbp",
}
POSITIONS = {"P": 1, "C": 2, "1B": 3, "2B": 4, "3B": 5, "SS": 6, "LF": 7, "CF": 8, "RF": 9, "DH": 10}
if set(BATTING_KEYS.values()) != set(BATTING_STATS) or set(PITCHING_KEYS.values()) != set(PITCHING_STATS):
    raise RuntimeError("BATTING_KEYS and PITCHING_KEYS must cover the stats in src/data/tables.py")


class MlbDataError(FetchError):
    """MLB sent data this code can't use, like a box score without the game's teams."""


# ---------------------------------------------------------------- schedules


@dataclass(frozen=True)
class ScheduledGame:
    """One game from MLB's schedule, in our terms.

    Home is the team whose ballpark it is, as in Retrosheet. When a game is moved to the
    other team's park and the scheduled home team still bats last, MLB keeps calling that
    team home and sets reverseHomeAwayStatus; we swap the two back and set home_bats_first.
    """

    game_pk: int  # MLB's game ID
    game_type: str  # R, F, D, L or W
    season: int
    us_date: date  # MLB's official date: the date at the ballpark (for a resumed game, the day it began)
    first_pitch_utc: datetime | None
    state: str  # final, postponed, cancelled, suspended, live or scheduled
    status: str  # MLB's own words, like "Final" or "Postponed"
    away_team_id: int
    home_team_id: int
    away_score: int | None
    home_score: int | None
    venue_id: int | None
    venue_name: str | None
    game_number: int  # Retrosheet's way: 0 for a single game, 1 or 2 in a doubleheader
    double_header: str  # MLB's flag: N (no), Y (one ticket) or S (split, two tickets)
    day_night: str | None
    scheduled_innings: int
    started_on: date | None = None  # for the resumed part of a suspended game: the day it began
    finishes_on: date | None = None  # for a suspended game: the day it's due to finish
    rescheduled_from: date | None = None  # for a makeup game: the day it was first planned
    completed_us_date: date | None = None  # set by played_games() for a game finished on a later day
    home_bats_first: bool = False  # the park's team batted first (MLB's reverseHomeAwayStatus)
    listed_on: date | None = None  # the schedule day this listing is on: a resumed game is listed on the day it ends
    away_probable_id: int | None = None  # the announced starting pitchers, when asked for (hydrate=probablePitcher)
    home_probable_id: int | None = None
    away_probable_name: str | None = None
    home_probable_name: str | None = None
    time_tbd: bool = False  # no set start time yet, like a doubleheader's game 2 ("game 2 follows game 1")


def _when(value: Any) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(UTC)


def _day(value: Any) -> date | None:
    return date.fromisoformat(str(value)[:10]) if value else None


def game_state(status: Mapping[str, Any]) -> str:
    """final, postponed, cancelled, suspended, live or scheduled, from MLB's status object."""
    coded = str(status.get("codedGameState", ""))
    words = str(status.get("detailedState", ""))
    if coded == "D" or words.startswith("Postponed"):
        return "postponed"
    if coded == "C" or words.startswith("Cancelled"):
        return "cancelled"
    if coded in {"T", "U"} or words.startswith("Suspended"):
        return "suspended"
    abstract = str(status.get("abstractGameState", ""))
    return {"Final": "final", "Live": "live"}.get(abstract, "scheduled")


def status_words(status: Mapping[str, Any]) -> str:
    """MLB's words for a game's state, with its reason for a game called off: "Postponed: Rain"."""
    words = str(status.get("detailedState", ""))
    reason = str(status.get("reason") or "").strip()
    if reason and ":" not in words and words.startswith(("Postponed", "Cancelled", "Suspended")):
        words = f"{words}: {reason}"
    return words[:40]


def parse_schedule(data: Mapping[str, Any]) -> list[ScheduledGame]:
    """Every regular-season and postseason game in a schedule reply, one entry per listing.

    A game can be listed twice (a postponed game on its first date and its makeup date,
    or a suspended game on the day it began and the day it finished); played_games()
    sorts that out.
    """
    games = []
    for day in data.get("dates", []):
        listed_on = _day(day.get("date"))
        for game in day.get("games", []):
            if game.get("gameType") not in GAME_TYPES:
                continue  # spring training, exhibitions and the All-Star game
            teams = game.get("teams", {})
            away, home = teams["away"], teams["home"]
            reverse = bool(game.get("reverseHomeAwayStatus"))
            if reverse:  # MLB's home team batted last in the other team's park: that park's team is our home
                away, home = home, away
            status = game.get("status", {})
            double_header = str(game.get("doubleHeader", "N"))
            games.append(ScheduledGame(
                game_pk=int(game["gamePk"]),
                game_type=str(game["gameType"]),
                season=int(game.get("season") or str(game["officialDate"])[:4]),
                us_date=date.fromisoformat(str(game["officialDate"])),
                first_pitch_utc=_when(game.get("gameDate")),
                state=game_state(status),
                status=status_words(status),
                away_team_id=int(away["team"]["id"]),
                home_team_id=int(home["team"]["id"]),
                away_score=away.get("score"),
                home_score=home.get("score"),
                venue_id=game.get("venue", {}).get("id"),
                venue_name=game.get("venue", {}).get("name"),
                game_number=0 if double_header == "N" else int(game.get("gameNumber", 1)),
                double_header=double_header,
                day_night=game.get("dayNight"),
                scheduled_innings=int(game.get("scheduledInnings") or 9),
                started_on=_day(game.get("resumedFromDate") or game.get("resumedFrom")),
                finishes_on=_day(game.get("resumeGameDate") or game.get("resumeDate")),
                rescheduled_from=_day(game.get("rescheduledFromDate") or game.get("rescheduledFrom")),
                home_bats_first=reverse,
                listed_on=listed_on,
                away_probable_id=_probable(away, "id"),
                home_probable_id=_probable(home, "id"),
                away_probable_name=_probable(away, "fullName"),
                home_probable_name=_probable(home, "fullName"),
                time_tbd=bool(status.get("startTimeTBD")),
            ))
    return games


def _probable(team: Mapping[str, Any], key: str) -> Any:
    """The team's announced starting pitcher's ID or name, or None while it's TBD (to be decided)."""
    pitcher = team.get("probablePitcher")
    if not isinstance(pitcher, Mapping) or pitcher.get(key) in (None, ""):
        return None
    return int(pitcher[key]) if key == "id" else str(pitcher[key])


def played_games(entries: Iterable[ScheduledGame]) -> list[ScheduledGame]:
    """One entry per game that was played to the end, dated the day it began.

    A suspended game keeps what its first day's listing says, as Retrosheet does: the day,
    first pitch, ballpark (some are finished in another park) and doubleheader number. Only
    the result comes from the listing where it ended, and completed_us_date is that
    listing's day (MLB keeps the first day as the resumed listing's officialDate).
    Postponed and cancelled listings are dropped: a postponed game shows up again on its
    makeup day.
    """
    def day(entry: ScheduledGame) -> date:
        return entry.listed_on or entry.us_date

    by_pk: dict[int, list[ScheduledGame]] = {}
    for entry in entries:
        by_pk.setdefault(entry.game_pk, []).append(entry)
    played = []
    for listings in by_pk.values():
        finals = [e for e in listings if e.state == "final"]
        if not finals:
            continue
        last = max(finals, key=day)
        started = [e for e in listings if e.state in ("final", "suspended")]
        first = min(started, key=day)
        began = min([e.started_on or e.us_date for e in finals] + [day(e) for e in started])
        ended = day(last)
        played.append(replace(first, state=last.state, status=last.status, away_score=last.away_score,
                              home_score=last.home_score, us_date=began,
                              completed_us_date=ended if ended != began else None))
    return sorted(played, key=lambda g: (g.us_date, g.home_team_id, g.game_number, g.game_pk))


# ---------------------------------------------------------------- box scores into our rows


def _numbers(stats: Mapping[str, Any], keys: Mapping[str, str]) -> dict[str, int | None]:
    out: dict[str, int | None] = {}
    for theirs, ours in keys.items():
        value = stats.get(theirs)
        out[ours] = int(value) if isinstance(value, (int, float)) or (isinstance(value, str) and value.isdigit()) \
            else None
    return out


def _positions(player: Mapping[str, Any]) -> list[str]:
    listed = [p.get("abbreviation", "") for p in player.get("allPositions") or []]
    return listed or [player.get("position", {}).get("abbreviation", "")]


def _split_name(full: str | None) -> tuple[str | None, str | None]:
    if not full:
        return None, None
    first, _, last = full.strip().partition(" ")
    return (first or None), (last or None)


def convert_game(
    game: ScheduledGame,
    box: Mapping[str, Any],
    line: Mapping[str, Any],
    home_code: str,
    people: Mapping[int, Mapping[str, Any]] | None = None,
) -> GameRows:
    """One finished game's box score and line score as rows for our tables.

    home_code is Retrosheet's code for the home team that season (like NYA), which goes
    into the game ID, so MLB's games get the same ID Retrosheet gives them.
    people holds player details from MlbApi.people(), for names and hands.
    When game.home_bats_first is set, MLB's box score calls our home team "away" (see
    ScheduledGame), so each side is read from the other half.
    """
    if game.state != "final":
        raise MlbDataError(f"Game {game.game_pk} isn't final ({game.status}), so it has no final box score yet.")
    game_id = f"{home_code}{game.us_date:%Y%m%d}{game.game_number}"
    rows = GameRows(game.season)
    mlb_side = {"away": "home", "home": "away"} if game.home_bats_first else {"away": "away", "home": "home"}
    totals = line.get("teams", {})
    runs = {side: totals.get(mlb_side[side], {}).get("runs", game.away_score if side == "away" else game.home_score)
            for side in ("away", "home")}
    if runs["away"] is None or runs["home"] is None:
        raise MlbDataError(f"Game {game.game_pk}'s line score has no final score.")
    teams = box.get("teams", {})
    if {"away", "home"} - set(teams):
        raise MlbDataError(f"Game {game.game_pk}'s box score has no teams.")

    innings_played = 0
    for inning in line.get("innings", []):
        for side in ("away", "home"):
            half = inning.get(mlb_side[side], {})
            if "runs" in half:  # an inning a team didn't bat in has no runs
                team_id = game.away_team_id if side == "away" else game.home_team_id
                rows.linescores.append({"game_id": game_id, "team_id": team_id, "inning": int(inning["num"]),
                                        "runs": int(half["runs"])})
                innings_played = max(innings_played, int(inning["num"]))

    starters: dict[str, int | None] = {}
    uses_dh = False
    for side in ("away", "home"):
        team = teams[mlb_side[side]]
        team_id = game.away_team_id if side == "away" else game.home_team_id
        other = "home" if side == "away" else "away"
        players = team.get("players", {})
        stats = team.get("teamStats", {})
        rows.team_games.append({
            "game_id": game_id, "team_id": team_id, "side": side,
            "opponent_id": game.home_team_id if side == "away" else game.away_team_id,
            "runs": runs[side], "won": None if runs[side] == runs[other] else runs[side] > runs[other],
            "lob": totals.get(mlb_side[side], {}).get("leftOnBase"), "errors": stats.get("fielding", {}).get("errors"),
            "double_plays": None,
            **_numbers(stats.get("batting", {}), TEAM_BATTING_KEYS),
            **_numbers(stats.get("pitching", {}), TEAM_PITCHING_KEYS),
        })
        pitchers = [int(p) for p in team.get("pitchers", [])]
        starters[side] = pitchers[0] if pitchers else None
        lineup = []
        for player in players.values():
            order = str(player.get("battingOrder") or "")
            if not order.isdigit():
                continue  # didn't bat
            player_id = int(player["person"]["id"])
            positions = _positions(player)
            rows.batting_lines.append({
                "game_id": game_id, "player_id": player_id, "team_id": team_id, "retro_id": None,
                "lineup_pos": int(order) // 100, "seq": int(order) % 100 + 1,
                "is_dh": "DH" in positions, "is_ph": "PH" in positions, "is_pr": "PR" in positions,
                **_numbers(player.get("stats", {}).get("batting", {}), BATTING_KEYS),
            })
            if int(order) % 100 == 0:  # started in this lineup spot
                first = positions[0]
                is_dh = first == "DH" or (first == "P" and "DH" in positions)  # a pitcher who is also the DH is DH
                uses_dh = uses_dh or is_dh
                lineup.append((int(order), player_id, 10 if is_dh else POSITIONS.get(first)))
        for order, player_id, position in sorted(lineup):
            rows.lineups.append({"game_id": game_id, "team_id": team_id, "batting_order": order // 100,
                                 "player_id": player_id, "position": position})
        for seq, player_id in enumerate(pitchers, start=1):
            pitching = players.get(f"ID{player_id}", {}).get("stats", {}).get("pitching", {})
            rows.pitching_lines.append({
                "game_id": game_id, "player_id": player_id, "team_id": team_id, "retro_id": None, "seq": seq,
                "win": bool(pitching.get("wins")), "loss": bool(pitching.get("losses")),
                "save": bool(pitching.get("saves")),
                **_numbers(pitching, PITCHING_KEYS),
            })
        for player in players.values():
            player_id = int(player["person"]["id"])
            if player_id not in pitchers and not str(player.get("battingOrder") or "").isdigit():
                continue  # on the bench or in the bullpen all game
            known = (people or {}).get(player_id)
            first, last = _split_name(player["person"].get("fullName"))
            rows.players[player_id] = {
                "player_id": player_id, "retro_id": None,
                "name_first": known.get("name_first") if known else first,
                "name_last": known.get("name_last") if known else last,
                "bats": known.get("bats") if known else None,
                "throws": known.get("throws") if known else None,
            }

    rows.games.append({
        "game_id": game_id, "game_pk": game.game_pk, "season": game.season, "us_date": game.us_date,
        "completed_us_date": game.completed_us_date, "game_number": game.game_number, "game_type": game.game_type,
        "away_team_id": game.away_team_id, "home_team_id": game.home_team_id, "venue_id": game.venue_id,
        "retro_park_id": None, "neutral_site": None, "first_pitch_utc": game.first_pitch_utc,
        "day_night": game.day_night,
        "scheduled_innings": int(line.get("scheduledInnings") or game.scheduled_innings),
        "innings_played": innings_played or None, "uses_dh": uses_dh,
        "extra_runner_rule": game.season >= 2020 and game.game_type == "R", "home_bats_first": game.home_bats_first,
        "away_runs": int(runs["away"]), "home_runs": int(runs["home"]),
        "away_starter_id": starters["away"], "home_starter_id": starters["home"], "source": "mlb",
    })
    rows.team_codes[game.home_team_id] = home_code
    return rows


def parse_people(data: Mapping[str, Any]) -> dict[int, dict[str, Any]]:
    """Names and hands from MLB's people reply. MLB writes a switch hitter as S; we write B."""
    out = {}
    for person in data.get("people", []):
        bats = (person.get("batSide") or {}).get("code")
        throws = (person.get("pitchHand") or {}).get("code")
        out[int(person["id"])] = {
            "player_id": int(person["id"]),
            "name_first": person.get("useName") or person.get("firstName"),
            "name_last": person.get("lastName"),
            "bats": "B" if bats == "S" else bats if bats in {"L", "R"} else None,
            "throws": "B" if throws == "S" else throws if throws in {"L", "R"} else None,
        }
    return out


# ---------------------------------------------------------------- the client


class MlbApi:
    """Asks the MLB Stats API, politely and through the disk cache."""

    def __init__(self, fetcher: Fetcher, base_url: str) -> None:
        self.fetcher = fetcher
        self.base_url = base_url.rstrip("/")

    @classmethod
    def from_config(cls, config: Config, transport: Transport | None = None) -> MlbApi:
        return cls(Fetcher.from_config(config, transport), config.settings.sources.mlb_api_url)

    def _get(self, path: str, cache_name: str, params: Mapping[str, str] | None = None,
             max_age_hours: float | None = None) -> Any:
        data = self.fetcher.get_json(f"{self.base_url}/{path}", f"mlb/{cache_name}", params, max_age_hours)
        if not isinstance(data, dict):
            raise MlbDataError(f"The MLB Stats API sent something unexpected for {path}.")
        return data

    def schedule(self, start: date, end: date, cache_name: str, max_age_hours: float | None = None,
                 hydrate: str | None = None) -> list[ScheduledGame]:
        """Every regular-season and postseason listing from start to end (US dates)."""
        params = {"sportId": "1", "startDate": start.isoformat(), "endDate": end.isoformat(),
                  "gameType": ",".join(GAME_TYPES)}
        if hydrate:
            params["hydrate"] = hydrate
        return parse_schedule(self._get("schedule", cache_name, params, max_age_hours))

    def season_schedule(self, season: int, today: date, fresh: bool = False) -> list[ScheduledGame]:
        """A whole season's schedule: kept for good once the season is over, else refreshed now and then.

        fresh=True asks MLB again whatever the saved copy's age.
        """
        start, end = date(season, *SEASON_START), date(season, *SEASON_END)
        max_age = 0.0 if fresh else None if today > end else LIVE_CACHE_HOURS
        return self.schedule(start, end, f"schedule/{season}.json", max_age)

    def season_start(self, season: int) -> date:
        """The regular season's first US date, as MLB lists it now (asked fresh each time)."""
        data = self._get(f"seasons/{season}", f"seasons/{season}.json", {"sportId": "1"}, 0.0)
        try:
            return date.fromisoformat(data["seasons"][0]["regularSeasonStartDate"])
        except (KeyError, IndexError, TypeError, ValueError):
            raise MlbDataError(f"The MLB Stats API didn't say when the {season} season starts.") from None

    def boxscore(self, game: ScheduledGame) -> dict[str, Any]:
        return self._get(f"game/{game.game_pk}/boxscore", f"boxscore/{game.game_pk}.json", None,
                         None if game.state == "final" else 0.0)

    def linescore(self, game: ScheduledGame) -> dict[str, Any]:
        return self._get(f"game/{game.game_pk}/linescore", f"linescore/{game.game_pk}.json", None,
                         None if game.state == "final" else 0.0)

    def people(self, player_ids: Iterable[int]) -> dict[int, dict[str, Any]]:
        """Names and hands for players, 100 to a call. Kept for 30 days."""
        ids = sorted(set(player_ids))
        out: dict[int, dict[str, Any]] = {}
        for start in range(0, len(ids), PEOPLE_PER_CALL):
            chunk = ",".join(str(i) for i in ids[start:start + PEOPLE_PER_CALL])
            name = hashlib.sha1(chunk.encode()).hexdigest()[:16]
            out.update(parse_people(self._get("people", f"people/{name}.json", {"personIds": chunk}, 24 * 30)))
        return out

    def teams(self, season: int) -> list[dict[str, Any]]:
        """MLB's 30 teams in a season, with their leagues."""
        data = self._get("teams", f"teams/{season}.json", {"sportId": "1", "season": str(season)})
        return list(data.get("teams", []))

    def venues(self, venue_ids: Iterable[int]) -> list[dict[str, Any]]:
        """Ballparks with their location, field and time zone details."""
        ids = ",".join(str(i) for i in sorted(set(venue_ids)))
        name = hashlib.sha1(ids.encode()).hexdigest()[:16]
        data = self._get("venues", f"venues/{name}.json",
                         {"venueIds": ids, "hydrate": "location,fieldInfo,timezone"}, 24 * 30)
        return list(data.get("venues", []))

    def game_rows(self, game: ScheduledGame, teams: TeamCodes, codes: Mapping[int, str] | None = None,
                  with_people: bool = True) -> GameRows:
        """One finished game in our format. codes: the Retrosheet codes teams used that season."""
        box, line = self.boxscore(game), self.linescore(game)
        home_code = teams.code_for(game.home_team_id, game.season, dict(codes or {}))
        people = None
        if with_people:
            ids = [int(p["person"]["id"]) for side in ("away", "home")
                   for p in box.get("teams", {}).get(side, {}).get("players", {}).values()]
            people = self.people(ids)
        return convert_game(game, box, line, home_code, people)
