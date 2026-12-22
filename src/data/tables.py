"""The history tables in data/mlb.db: every game since 2015, in one format for every source.

Retrosheet (history) and the MLB Stats API (this season) both turn into these rows, so
later phases never need to know where a game came from. Inside these tables:

- a game is known by a Retrosheet-style ID: home team code + date + game number, like
  NYA202404010 (game number 0 for a single game, 1 or 2 in a doubleheader). MLB's own
  game ID (gamePk) sits beside it once the two are linked;
- a player by his MLB ID (the one Statcast uses), a team by its MLB team ID and a
  ballpark by its MLB venue ID. Retrosheet's codes are kept beside them.

Every column is explained in docs/data_dictionary.md.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    delete,
    func,
    insert,
    select,
    update,
)
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Mapped, Session, mapped_column

from src.db import HistoryBase, UTCDateTime
from src.timeutil import now_utc

# Fielding positions, as numbers in the lineups table (the scorekeeper's numbers, plus 10 for DH)
POSITIONS = {1: "P", 2: "C", 3: "1B", 4: "2B", 5: "3B", 6: "SS", 7: "LF", 8: "CF", 9: "RF", 10: "DH"}

# MLB's game types, which we use for every source
GAME_TYPES = {
    "R": "regular season",
    "F": "wild card series",
    "D": "division series",
    "L": "league championship series",
    "W": "World Series",
    "P": "postseason, round not known yet",
}

# The batting and pitching numbers both sources give us, in the order of the tables below
BATTING_STATS = (
    "pa", "ab", "r", "h", "doubles", "triples", "hr", "rbi", "sh", "sf",
    "hbp", "bb", "ibb", "k", "sb", "cs", "gdp", "xi",
)
PITCHING_STATS = (
    "outs", "bf", "h", "doubles", "triples", "hr", "r", "er", "bb", "ibb",
    "k", "hbp", "wp", "bk", "sh", "sf",
)


class Team(HistoryBase):
    """One team in one season."""

    __tablename__ = "teams"
    __table_args__ = (UniqueConstraint("season", "retro_code"),)

    season: Mapped[int] = mapped_column(Integer, primary_key=True)
    team_id: Mapped[int] = mapped_column(Integer, primary_key=True)  # MLB team ID, the same every season
    retro_code: Mapped[str] = mapped_column(String(3))  # Retrosheet's code that season, like NYA
    name: Mapped[str] = mapped_column(String(60))
    league: Mapped[str] = mapped_column(String(2))  # AL or NL


class Venue(HistoryBase):
    """One ballpark. Teams move, so parks are listed on their own, not per team."""

    __tablename__ = "venues"

    venue_id: Mapped[int] = mapped_column(Integer, primary_key=True)  # MLB venue ID
    retro_park_id: Mapped[str | None] = mapped_column(String(5), index=True)  # Retrosheet's park code
    name: Mapped[str] = mapped_column(String(80))
    city: Mapped[str | None] = mapped_column(String(60))
    country: Mapped[str | None] = mapped_column(String(40))
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    elevation_ft: Mapped[int | None] = mapped_column(Integer)
    roof: Mapped[str | None] = mapped_column(String(12))  # open, retractable or dome
    cf_bearing_deg: Mapped[float | None] = mapped_column(Float)  # compass direction, home plate to center field
    time_zone: Mapped[str | None] = mapped_column(String(40))  # like America/New_York
    neutral: Mapped[bool] = mapped_column(Boolean, default=False)  # a one-off site, like London or Tokyo
    source: Mapped[str] = mapped_column(String(30))  # where the facts came from: mlb, static or both


class Game(HistoryBase):
    """One game: who, when, where, the final score and the starting pitchers."""

    __tablename__ = "games"
    __table_args__ = (UniqueConstraint("us_date", "home_team_id", "game_number"),)

    game_id: Mapped[str] = mapped_column(String(12), primary_key=True)  # like NYA202404010
    game_pk: Mapped[int | None] = mapped_column(Integer, unique=True)  # MLB's game ID, once linked
    season: Mapped[int] = mapped_column(Integer, index=True)
    us_date: Mapped[date] = mapped_column(Date, index=True)  # the date at the ballpark
    completed_us_date: Mapped[date | None] = mapped_column(Date)  # a suspended game's finishing date, else empty
    game_number: Mapped[int] = mapped_column(Integer)  # 0 single game; 1 or 2 in a doubleheader
    game_type: Mapped[str] = mapped_column(String(1))  # see GAME_TYPES
    away_team_id: Mapped[int] = mapped_column(Integer, index=True)
    home_team_id: Mapped[int] = mapped_column(Integer, index=True)
    venue_id: Mapped[int | None] = mapped_column(Integer, index=True)
    retro_park_id: Mapped[str | None] = mapped_column(String(5))
    neutral_site: Mapped[bool | None] = mapped_column(Boolean)  # not the home team's usual park that season
    first_pitch_utc: Mapped[datetime | None] = mapped_column(UTCDateTime)
    day_night: Mapped[str | None] = mapped_column(String(5))  # day or night
    scheduled_innings: Mapped[int] = mapped_column(Integer)  # 9, or 7 in 2020-2021 doubleheaders
    innings_played: Mapped[int | None] = mapped_column(Integer)
    uses_dh: Mapped[bool] = mapped_column(Boolean)
    extra_runner_rule: Mapped[bool] = mapped_column(Boolean)  # runner on 2nd base in extra innings
    home_bats_first: Mapped[bool] = mapped_column(Boolean, default=False)  # rare, at some neutral sites
    away_runs: Mapped[int] = mapped_column(Integer)
    home_runs: Mapped[int] = mapped_column(Integer)
    away_starter_id: Mapped[int | None] = mapped_column(Integer)  # MLB player ID
    home_starter_id: Mapped[int | None] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(12))  # retrosheet or mlb


class Linescore(HistoryBase):
    """Runs one team scored in one inning. An inning a team didn't bat in has no row."""

    __tablename__ = "linescores"

    game_id: Mapped[str] = mapped_column(String(12), ForeignKey("games.game_id"), primary_key=True)
    team_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    inning: Mapped[int] = mapped_column(Integer, primary_key=True)
    runs: Mapped[int] = mapped_column(Integer)


class TeamGame(HistoryBase):
    """One team's totals in one game: batting, pitching and fielding."""

    __tablename__ = "team_games"

    game_id: Mapped[str] = mapped_column(String(12), ForeignKey("games.game_id"), primary_key=True)
    team_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    side: Mapped[str] = mapped_column(String(4))  # away or home
    opponent_id: Mapped[int] = mapped_column(Integer)
    runs: Mapped[int] = mapped_column(Integer)
    won: Mapped[bool | None] = mapped_column(Boolean)  # empty for a tie
    lob: Mapped[int | None] = mapped_column(Integer)  # runners left on base
    errors: Mapped[int | None] = mapped_column(Integer)
    double_plays: Mapped[int | None] = mapped_column(Integer)  # turned by this team's fielders
    # batting totals
    b_pa: Mapped[int | None] = mapped_column(Integer)
    b_ab: Mapped[int | None] = mapped_column(Integer)
    b_h: Mapped[int | None] = mapped_column(Integer)
    b_doubles: Mapped[int | None] = mapped_column(Integer)
    b_triples: Mapped[int | None] = mapped_column(Integer)
    b_hr: Mapped[int | None] = mapped_column(Integer)
    b_bb: Mapped[int | None] = mapped_column(Integer)
    b_ibb: Mapped[int | None] = mapped_column(Integer)
    b_hbp: Mapped[int | None] = mapped_column(Integer)
    b_k: Mapped[int | None] = mapped_column(Integer)
    b_sb: Mapped[int | None] = mapped_column(Integer)
    b_cs: Mapped[int | None] = mapped_column(Integer)
    b_sh: Mapped[int | None] = mapped_column(Integer)
    b_sf: Mapped[int | None] = mapped_column(Integer)
    b_gdp: Mapped[int | None] = mapped_column(Integer)
    # pitching totals
    p_outs: Mapped[int | None] = mapped_column(Integer)
    p_bf: Mapped[int | None] = mapped_column(Integer)
    p_h: Mapped[int | None] = mapped_column(Integer)
    p_hr: Mapped[int | None] = mapped_column(Integer)
    p_r: Mapped[int | None] = mapped_column(Integer)
    p_er: Mapped[int | None] = mapped_column(Integer)
    p_bb: Mapped[int | None] = mapped_column(Integer)
    p_k: Mapped[int | None] = mapped_column(Integer)
    p_hbp: Mapped[int | None] = mapped_column(Integer)


class BattingLine(HistoryBase):
    """One player's batting in one game."""

    __tablename__ = "batting_lines"
    __table_args__ = (Index("ix_batting_lines_player", "player_id", "game_id"),)

    game_id: Mapped[str] = mapped_column(String(12), ForeignKey("games.game_id"), primary_key=True)
    player_id: Mapped[int] = mapped_column(Integer, primary_key=True)  # MLB player ID
    team_id: Mapped[int] = mapped_column(Integer)
    retro_id: Mapped[str | None] = mapped_column(String(8))
    lineup_pos: Mapped[int | None] = mapped_column(Integer)  # 1 to 9
    seq: Mapped[int | None] = mapped_column(Integer)  # 1 = started in that lineup spot, 2 = first sub there
    is_dh: Mapped[bool] = mapped_column(Boolean, default=False)
    is_ph: Mapped[bool] = mapped_column(Boolean, default=False)  # pinch hitter
    is_pr: Mapped[bool] = mapped_column(Boolean, default=False)  # pinch runner
    pa: Mapped[int | None] = mapped_column(Integer)
    ab: Mapped[int | None] = mapped_column(Integer)
    r: Mapped[int | None] = mapped_column(Integer)
    h: Mapped[int | None] = mapped_column(Integer)
    doubles: Mapped[int | None] = mapped_column(Integer)
    triples: Mapped[int | None] = mapped_column(Integer)
    hr: Mapped[int | None] = mapped_column(Integer)
    rbi: Mapped[int | None] = mapped_column(Integer)
    sh: Mapped[int | None] = mapped_column(Integer)
    sf: Mapped[int | None] = mapped_column(Integer)
    hbp: Mapped[int | None] = mapped_column(Integer)
    bb: Mapped[int | None] = mapped_column(Integer)
    ibb: Mapped[int | None] = mapped_column(Integer)
    k: Mapped[int | None] = mapped_column(Integer)
    sb: Mapped[int | None] = mapped_column(Integer)
    cs: Mapped[int | None] = mapped_column(Integer)
    gdp: Mapped[int | None] = mapped_column(Integer)
    xi: Mapped[int | None] = mapped_column(Integer)  # reached on catcher's interference


class PitchingLine(HistoryBase):
    """One pitcher's line in one game."""

    __tablename__ = "pitching_lines"
    __table_args__ = (Index("ix_pitching_lines_player", "player_id", "game_id"),)

    game_id: Mapped[str] = mapped_column(String(12), ForeignKey("games.game_id"), primary_key=True)
    player_id: Mapped[int] = mapped_column(Integer, primary_key=True)  # MLB player ID
    team_id: Mapped[int] = mapped_column(Integer)
    retro_id: Mapped[str | None] = mapped_column(String(8))
    seq: Mapped[int] = mapped_column(Integer)  # 1 = starting pitcher, 2 = second pitcher, ...
    outs: Mapped[int | None] = mapped_column(Integer)  # outs recorded; 3 outs = 1 inning
    bf: Mapped[int | None] = mapped_column(Integer)  # batters faced
    h: Mapped[int | None] = mapped_column(Integer)
    doubles: Mapped[int | None] = mapped_column(Integer)
    triples: Mapped[int | None] = mapped_column(Integer)
    hr: Mapped[int | None] = mapped_column(Integer)
    r: Mapped[int | None] = mapped_column(Integer)
    er: Mapped[int | None] = mapped_column(Integer)
    bb: Mapped[int | None] = mapped_column(Integer)
    ibb: Mapped[int | None] = mapped_column(Integer)
    k: Mapped[int | None] = mapped_column(Integer)
    hbp: Mapped[int | None] = mapped_column(Integer)
    wp: Mapped[int | None] = mapped_column(Integer)
    bk: Mapped[int | None] = mapped_column(Integer)
    sh: Mapped[int | None] = mapped_column(Integer)
    sf: Mapped[int | None] = mapped_column(Integer)
    win: Mapped[bool] = mapped_column(Boolean, default=False)
    loss: Mapped[bool] = mapped_column(Boolean, default=False)
    save: Mapped[bool] = mapped_column(Boolean, default=False)


class LineupSlot(HistoryBase):
    """One spot in a starting lineup: who batted there and where he started in the field."""

    __tablename__ = "lineups"

    game_id: Mapped[str] = mapped_column(String(12), ForeignKey("games.game_id"), primary_key=True)
    team_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batting_order: Mapped[int] = mapped_column(Integer, primary_key=True)  # 1 to 9
    player_id: Mapped[int] = mapped_column(Integer)
    position: Mapped[int | None] = mapped_column(Integer)  # see POSITIONS: 1 = P ... 10 = DH


class Player(HistoryBase):
    """One player: names, how he bats and throws, and his IDs."""

    __tablename__ = "players"

    player_id: Mapped[int] = mapped_column(Integer, primary_key=True)  # MLB ID; below 0 = temporary, see backfill
    retro_id: Mapped[str | None] = mapped_column(String(8), unique=True)
    name_first: Mapped[str | None] = mapped_column(String(40))
    name_last: Mapped[str | None] = mapped_column(String(40))
    bats: Mapped[str | None] = mapped_column(String(1))  # L, R or B (both)
    throws: Mapped[str | None] = mapped_column(String(1))  # L or R


class IdMap(HistoryBase):
    """The Chadwick Bureau register's IDs for one person, so every source's player IDs link up."""

    __tablename__ = "id_map"

    key_person: Mapped[str] = mapped_column(String(8), primary_key=True)  # the register's own ID
    mlbam_id: Mapped[int | None] = mapped_column(Integer, unique=True)  # MLB and Statcast
    retro_id: Mapped[str | None] = mapped_column(String(8), unique=True)
    bbref_id: Mapped[str | None] = mapped_column(String(12))  # Baseball-Reference
    fangraphs_id: Mapped[str | None] = mapped_column(String(12))
    name_first: Mapped[str | None] = mapped_column(String(40))
    name_last: Mapped[str | None] = mapped_column(String(40))
    mlb_played_first: Mapped[int | None] = mapped_column(Integer)  # first and last MLB seasons played
    mlb_played_last: Mapped[int | None] = mapped_column(Integer)


class Weather(HistoryBase):
    """The day-ahead forecast for one game's first pitch, as it was known before the prediction moment.

    Only games from settings weather.first_season (2024) have a row: Open-Meteo's archive of
    past forecasts starts in January 2024, so an earlier game has no row, which the model
    treats as missing (never as zeros).
    """

    __tablename__ = "weather"

    game_id: Mapped[str] = mapped_column(String(12), ForeignKey("games.game_id"), primary_key=True)
    venue_id: Mapped[int] = mapped_column(Integer)
    roof: Mapped[str] = mapped_column(String(8))  # open, closed (a dome) or unknown (a retractable roof)
    forecast_for_utc: Mapped[datetime] = mapped_column(UTCDateTime)  # the hour the values describe: first pitch
    lead_hours: Mapped[int | None] = mapped_column(Integer)  # made this many hours before that hour; empty for domes
    temperature_c: Mapped[float | None] = mapped_column(Float)
    humidity_pct: Mapped[float | None] = mapped_column(Float)
    wind_kmh: Mapped[float | None] = mapped_column(Float)  # wind speed 10 m above the ground
    wind_from_deg: Mapped[float | None] = mapped_column(Float)  # where the wind comes from: 0 north, 90 east
    wind_out_kmh: Mapped[float | None] = mapped_column(Float)  # the part blowing toward center field; below 0 = in
    precip_mm: Mapped[float | None] = mapped_column(Float)  # rain forecast over the game's first hours
    source: Mapped[str] = mapped_column(String(20))  # open-meteo, or dome for the neutral indoor values


class OddsLine(HistoryBase):
    """One past price: a game, a market, a side, a book and the moment (opening, 3 PM or closing).

    Moneyline rows name the team the price backs (team_id), so a game whose home team
    a source lists differently from us still reads right. Totals rows say over or under
    and carry the line, like 8.5.
    """

    __tablename__ = "odds_history"
    __table_args__ = (
        UniqueConstraint("source", "event_id", "market", "outcome", "book", "kind"),
        Index("ix_odds_history_game", "game_id", "market", "kind"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(20))  # free_2025 (Hugging Face) or odds_api
    event_id: Mapped[str] = mapped_column(String(40))  # the source's own game ID
    season: Mapped[int] = mapped_column(Integer, index=True)
    us_date: Mapped[date] = mapped_column(Date)  # the game's date as the source gives it (US Eastern)
    start_utc: Mapped[datetime | None] = mapped_column(UTCDateTime)  # first pitch as the source gives it
    home_team: Mapped[str] = mapped_column(String(40))  # the source's team names, to check links by eye
    away_team: Mapped[str] = mapped_column(String(40))
    game_id: Mapped[str | None] = mapped_column(String(12), ForeignKey("games.game_id"))  # our game, once linked
    market: Mapped[str] = mapped_column(String(10))  # moneyline or total
    outcome: Mapped[str] = mapped_column(String(5))  # moneyline: home or away as the source lists; total: over or under
    team_id: Mapped[int | None] = mapped_column(Integer)  # moneyline: the MLB team this price backs
    line: Mapped[float | None] = mapped_column(Float)  # total: the line, like 8.5
    book: Mapped[str] = mapped_column(String(30))  # a bookmaker, like pinnacle, or consensus
    price: Mapped[float | None] = mapped_column(Float)  # decimal odds; empty when the source gives only the line
    fair: Mapped[bool] = mapped_column(Boolean)  # true when the book's margin is already taken out
    kind: Mapped[str] = mapped_column(String(8))  # opening, 3pm or closing
    taken_at_utc: Mapped[datetime | None] = mapped_column(UTCDateTime)  # when the price was seen, if the source says
    books: Mapped[int | None] = mapped_column(Integer)  # how many bookmakers went into a consensus price


class Load(HistoryBase):
    """What the backfill has finished, so a stopped backfill carries on where it left off."""

    __tablename__ = "loads"

    season: Mapped[int] = mapped_column(Integer, primary_key=True)  # 0 for parts that cover every season
    part: Mapped[str] = mapped_column(String(20), primary_key=True)  # like retrosheet, link or players
    rows: Mapped[int] = mapped_column(Integer)
    detail: Mapped[str | None] = mapped_column(String(400))
    finished_at: Mapped[datetime] = mapped_column(UTCDateTime)


class LoadNote(HistoryBase):
    """Odd things noticed while loading or linking a season, kept for the data report."""

    __tablename__ = "load_notes"

    season: Mapped[int] = mapped_column(Integer, primary_key=True)  # 0 for parts that cover every season
    part: Mapped[str] = mapped_column(String(20), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True)  # 1, 2, 3... in the order noticed
    text: Mapped[str] = mapped_column(String(500))


# The tables a season's games fill, children first, so a season can be cleared and loaded again
SEASON_TABLES = (Linescore, TeamGame, BattingLine, PitchingLine, LineupSlot, Game)
SQLITE_BATCH = 500  # rows per IN (...) list, well under SQLite's limit on query values


# ---------------------------------------------------------------- rows on their way in


@dataclass
class GameRows:
    """Games from one source, turned into rows for the tables above, before they're saved.

    Retrosheet's reader and the MLB Stats API's converter both fill one of these, so the
    saving code below never needs to know where a game came from.
    """

    season: int
    games: list[dict[str, Any]] = field(default_factory=list)
    linescores: list[dict[str, Any]] = field(default_factory=list)
    team_games: list[dict[str, Any]] = field(default_factory=list)
    batting_lines: list[dict[str, Any]] = field(default_factory=list)
    pitching_lines: list[dict[str, Any]] = field(default_factory=list)
    lineups: list[dict[str, Any]] = field(default_factory=list)
    players: dict[int, dict[str, Any]] = field(default_factory=dict)  # by our player ID
    team_codes: dict[int, str] = field(default_factory=dict)  # MLB team ID -> Retrosheet code used that season
    skipped: Counter[str] = field(default_factory=Counter)  # games left out, by their game type
    unmapped_players: dict[str, int] = field(default_factory=dict)  # Retrosheet ID -> temporary player ID
    problems: list[str] = field(default_factory=list)  # odd things worth a line in the data report

    def counts(self) -> dict[str, int]:
        """How many rows of each kind, for logs and the data report."""
        return {
            "games": len(self.games), "linescores": len(self.linescores), "team_games": len(self.team_games),
            "batting_lines": len(self.batting_lines), "pitching_lines": len(self.pitching_lines),
            "lineups": len(self.lineups), "players": len(self.players),
        }

    def game_ids(self) -> set[str]:
        return {game["game_id"] for game in self.games}

    def merge(self, other: GameRows) -> int:
        """Add the other rows' games that aren't here yet, like postseason games from a second file.

        Returns how many games were added.
        """
        new = other.game_ids() - self.game_ids()
        for name in ("games", "linescores", "team_games", "batting_lines", "pitching_lines", "lineups"):
            getattr(self, name).extend(row for row in getattr(other, name) if row["game_id"] in new)
        self.games.sort(key=lambda g: (g["us_date"], g["game_id"]))
        for player_id, player in other.players.items():
            self.players.setdefault(player_id, player)
        for team_id, code in other.team_codes.items():
            self.team_codes.setdefault(team_id, code)
        self.skipped.update(other.skipped)
        self.unmapped_players.update(other.unmapped_players)
        self.problems.extend(other.problems)
        return len(new)


# ---------------------------------------------------------------- saving


def _batches(items: Sequence[Any], size: int = SQLITE_BATCH) -> Iterable[Sequence[Any]]:
    for start in range(0, len(items), size):
        yield items[start:start + size]


def replace_season(session: Session, rows: GameRows) -> None:
    """Swap everything stored for rows.season for these rows.

    Run it inside one transaction (with session.begin():) so a stop halfway leaves the
    old season untouched. Loading the same season twice never adds duplicates. Links to
    MLB's game IDs belong to the old rows, so that season's later backfill parts (and
    backfill-extra's weather and odds links) are marked as not done; the season's weather
    rows go, and its odds rows stay but lose their link to a game until relinked.
    """
    season_games = select(Game.game_id).where(Game.season == rows.season)
    session.execute(delete(Weather).where(Weather.game_id.in_(season_games)))
    session.execute(update(OddsLine).where(OddsLine.game_id.in_(season_games)).values(game_id=None))
    for model in SEASON_TABLES[:-1]:
        session.execute(delete(model).where(model.game_id.in_(season_games)))
    session.execute(delete(Game).where(Game.season == rows.season))
    session.execute(delete(Load).where(Load.season == rows.season, Load.part != "retrosheet"))
    session.execute(delete(LoadNote).where(LoadNote.season == rows.season, LoadNote.part != "retrosheet"))
    for model, items in (
        (Game, rows.games), (Linescore, rows.linescores), (TeamGame, rows.team_games),
        (BattingLine, rows.batting_lines), (PitchingLine, rows.pitching_lines), (LineupSlot, rows.lineups),
    ):
        if items:
            session.execute(insert(model), items)


def replace_games(session: Session, rows: GameRows) -> int:
    """Swap the stored rows of just these games for these rows (the results job adds a day's games this way).

    Run it inside one transaction. The game's own row is updated in place, so its weather and odds
    rows keep their link; everything else about the game is replaced, so adding the same game twice
    never makes duplicates.
    """
    ids = sorted(rows.game_ids())
    for chunk in _batches(ids):
        for model in SEASON_TABLES[:-1]:
            session.execute(delete(model).where(model.game_id.in_(chunk)))
    if rows.games:
        statement = sqlite_insert(Game)
        columns = [c.name for c in Game.__table__.columns if c.name != "game_id"]
        session.execute(statement.on_conflict_do_update(index_elements=[Game.game_id],
                                                        set_={name: statement.excluded[name] for name in columns}),
                        rows.games)
    for model, items in ((Linescore, rows.linescores), (TeamGame, rows.team_games),
                         (BattingLine, rows.batting_lines), (PitchingLine, rows.pitching_lines),
                         (LineupSlot, rows.lineups)):
        if items:
            session.execute(insert(model), items)
    return len(ids)


def save_players(session: Session, players: Iterable[dict[str, Any]]) -> int:
    """Add players, or update the names, bats and throws of ones already stored.

    A detail the new rows leave empty (MLB's box scores don't say how a player bats, for
    example) keeps the value stored before. A player stored earlier under a temporary ID
    (before the Chadwick register knew him) moves to his real MLB ID here.
    """
    items = list({p["player_id"]: p for p in players}.values())
    if not items:
        return 0
    real_ids = {p["retro_id"]: p["player_id"] for p in items if p.get("retro_id")}
    retro_ids = list(real_ids)
    for chunk in _batches(retro_ids):
        stored = session.execute(select(Player.player_id, Player.retro_id).where(Player.retro_id.in_(chunk)))
        stale = [player_id for player_id, retro_id in stored if real_ids[retro_id] != player_id]
        if stale:
            session.execute(delete(Player).where(Player.player_id.in_(stale)))
    statement = sqlite_insert(Player)
    session.execute(
        statement.on_conflict_do_update(  # a detail the new row doesn't know keeps its stored value
            index_elements=[Player.player_id],
            set_={name: func.coalesce(statement.excluded[name], Player.__table__.c[name])
                  for name in ("retro_id", "name_first", "name_last", "bats", "throws")},
        ),
        [{key: p.get(key) for key in ("player_id", "retro_id", "name_first", "name_last", "bats", "throws")}
         for p in items],
    )
    return len(items)


def replace_teams(session: Session, season: int, teams: Iterable[dict[str, Any]]) -> int:
    """Store the season's teams, replacing any stored before."""
    items = list(teams)
    session.execute(delete(Team).where(Team.season == season))
    if items:
        session.execute(insert(Team), [{**team, "season": season} for team in items])
    return len(items)


def mark_loaded(session: Session, season: int, part: str, rows: int, detail: str | None = None) -> None:
    """Note that a part of the backfill finished, so a later run can skip it."""
    session.merge(Load(season=season, part=part, rows=rows, detail=(detail or "")[:400] or None,
                       finished_at=now_utc()))


def loaded_parts(session: Session) -> dict[tuple[int, str], Load]:
    """Every finished backfill part, by (season, part)."""
    return {(load.season, load.part): load for load in session.scalars(select(Load))}


def forget_loads(session: Session, season: int, parts: Iterable[str] | None = None) -> None:
    """Mark a season's parts (or all of them) as not done, so the next backfill redoes them."""
    query = delete(Load).where(Load.season == season)
    if parts is not None:
        query = query.where(Load.part.in_(list(parts)))
    session.execute(query)


def replace_notes(session: Session, season: int, part: str, notes: Iterable[str]) -> int:
    """Store the notes from one backfill part, replacing that part's earlier notes."""
    items = [{"season": season, "part": part, "seq": n, "text": text[:500]} for n, text in enumerate(notes, start=1)]
    session.execute(delete(LoadNote).where(LoadNote.season == season, LoadNote.part == part))
    if items:
        session.execute(insert(LoadNote), items)
    return len(items)


def stored_notes(session: Session) -> dict[tuple[int, str], list[str]]:
    """Every stored note, by (season, part), in the order noticed."""
    out: dict[tuple[int, str], list[str]] = {}
    for note in session.scalars(select(LoadNote).order_by(LoadNote.season, LoadNote.part, LoadNote.seq)):
        out.setdefault((note.season, note.part), []).append(note.text)
    return out
