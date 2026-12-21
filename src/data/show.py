"""One stored game in plain words, to check our data against mlb.com by eye.

    python manage.py game NYA202404010     (our game ID: home team, date, game number)
    python manage.py game 745444           (MLB's game ID, gamePk)

It prints the score, runs by inning, the starting pitchers and both starting lineups,
with a link to the same game on mlb.com. Phase 1's partner check uses it.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.data.errors import DataError
from src.data.tables import POSITIONS, Game, Linescore, LineupSlot, Player, Team, Venue
from src.timeutil import format_manila

GAME_TYPE_WORDS = {"R": "regular season", "F": "wild card series", "D": "division series",
                   "L": "league championship series", "W": "World Series", "P": "postseason"}


class GameNotFoundError(DataError):
    """No stored game has that ID."""


def find_game(session: Session, key: str) -> Game:
    """A stored game by our game ID (like NYA202404010) or MLB's gamePk (like 745444)."""
    text = key.strip().upper()
    game = (session.scalar(select(Game).where(Game.game_pk == int(text))) if text.isdigit()
            else session.get(Game, text))
    if game is None:
        raise GameNotFoundError(
            f"No game {key!r} in data/mlb.db. Use our game ID, like NYA202404010 (home team code, date, game "
            "number), or MLB's game number from the mlb.com address, like 745444. Has the backfill run?"
        )
    return game


def describe_game(session: Session, key: str) -> str:
    game = find_game(session, key)
    teams = {t.team_id: t.name for t in session.scalars(select(Team).where(Team.season == game.season))}
    away = teams.get(game.away_team_id, f"team {game.away_team_id}")
    home = teams.get(game.home_team_id, f"team {game.home_team_id}")
    slots = list(session.scalars(select(LineupSlot).where(LineupSlot.game_id == game.game_id)
                                 .order_by(LineupSlot.team_id, LineupSlot.batting_order)))
    wanted = {s.player_id for s in slots} | {game.away_starter_id, game.home_starter_id}
    names = {p.player_id: f"{p.name_first or ''} {p.name_last or ''}".strip() or str(p.player_id)
             for p in session.scalars(select(Player).where(Player.player_id.in_([w for w in wanted if w])))}

    def who(player_id: int | None) -> str:
        return "unknown" if player_id is None else names.get(player_id, f"player {player_id}")

    kind = GAME_TYPE_WORDS.get(game.game_type, game.game_type)
    number = f", game {game.game_number} of a doubleheader" if game.game_number else ""
    lines = [f"{game.game_id}{f' (MLB game {game.game_pk})' if game.game_pk else ''}: {away} at {home}",
             f"US date {game.us_date:%a %d %b %Y}{number}, {kind}"]
    if game.completed_us_date:
        lines.append(f"Suspended, finished on {game.completed_us_date:%a %d %b %Y}")
    if game.first_pitch_utc:
        lines.append(f"First pitch: {format_manila(game.first_pitch_utc)}, Manila time")
    if game.venue_id is not None:
        venue = session.get(Venue, game.venue_id)
        lines.append(f"Ballpark: {venue.name if venue else 'venue ' + str(game.venue_id)}")
    if game.home_bats_first:  # a game moved to the visitors' park, where they still batted last
        lines.append(f"{home} batted first in its own park, so mlb.com lists {away} as the home team")
    innings = f"{game.innings_played} innings" if game.innings_played else "innings unknown"
    if game.scheduled_innings != 9:
        innings += f", scheduled for {game.scheduled_innings}"
    lines += ["", f"Final: {away} {game.away_runs}, {home} {game.home_runs} ({innings})", ""]

    runs = {(r.team_id, r.inning): r.runs for r in
            session.scalars(select(Linescore).where(Linescore.game_id == game.game_id))}
    last = max([inning for _, inning in runs] or [0])
    width = max(len(away), len(home))
    lines.append(" " * width + "  " + " ".join(f"{i:>2}" for i in range(1, last + 1)) + "   R")
    for team_id, name, total in ((game.away_team_id, away, game.away_runs), (game.home_team_id, home, game.home_runs)):
        cells = " ".join(f"{runs[(team_id, i)]:>2}" if (team_id, i) in runs else " x" for i in range(1, last + 1))
        lines.append(f"{name:<{width}}  {cells}  {total:>2}")

    lines += ["", "Starting pitchers:", f"  {away}: {who(game.away_starter_id)}",
              f"  {home}: {who(game.home_starter_id)}"]
    for team_id, name in ((game.away_team_id, away), (game.home_team_id, home)):
        lines += ["", f"{name} lineup:"]
        lines += [f"  {s.batting_order}. {who(s.player_id)} ({POSITIONS.get(s.position or 0, '?')})"
                  for s in slots if s.team_id == team_id] or ["  not stored"]
    if game.game_pk:
        lines += ["", f"Compare with mlb.com: https://www.mlb.com/gameday/{game.game_pk}"]
    return "\n".join(lines)
