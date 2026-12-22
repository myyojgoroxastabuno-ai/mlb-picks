"""Team codes: Retrosheet's three-letter codes and MLB's team IDs, from data/static/teams.csv.

Retrosheet calls the Yankees NYA and MLB calls them 147. Inside our tables a team is its
MLB team ID, which stays the same when a team moves or changes its name, so the A's are
133 in Oakland and in Sacramento alike. The file lists every code from 2015 on; a code
missing from it stops the backfill with a message saying which row to add.

From 2025 the file lists three possible codes for the A's (OAK, ATH and SAC), because
we haven't seen which one Retrosheet uses for Sacramento. The data settles it: the
backfill records the code each team really used, and unused rows do no harm.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from src.data.errors import DataError

TEAMS_FILE = "data/static/teams.csv"


class UnknownTeamError(DataError):
    """A team code that data/static/teams.csv doesn't list for that season."""


@dataclass(frozen=True)
class TeamRow:
    retro_code: str
    team_id: int
    league: str
    first_season: int
    last_season: int
    name: str
    short_name: str = ""  # like "Red Sox", for messages; empty: the name's last word


class TeamCodes:
    """Looks up MLB team IDs from Retrosheet codes, season by season."""

    def __init__(self, rows: list[TeamRow]) -> None:
        self.rows = rows

    @classmethod
    def load(cls, root: Path) -> TeamCodes:
        path = Path(root) / TEAMS_FILE
        if not path.exists():
            raise UnknownTeamError(f"{TEAMS_FILE} is missing. It's part of the repo: run 'git checkout {TEAMS_FILE}'.")
        with path.open(encoding="utf-8-sig", newline="") as handle:
            rows = [
                TeamRow(
                    retro_code=row["retro_code"].strip().upper(),
                    team_id=int(row["team_id"]),
                    league=row["league"].strip().upper(),
                    first_season=int(row["first_season"]),
                    last_season=int(row["last_season"]),
                    name=row["name"].strip(),
                    short_name=(row.get("short_name") or "").strip(),
                )
                for row in csv.DictReader(handle)
            ]
        return cls(rows)

    def _row(self, code: str, season: int) -> TeamRow | None:
        code = code.strip().upper()
        return next((r for r in self.rows if r.retro_code == code and r.first_season <= season <= r.last_season), None)

    def team_id(self, code: str, season: int) -> int:
        """MLB's team ID for a Retrosheet code in a season, like ('NYA', 2024) -> 147."""
        row = self._row(code, season)
        if row is None:
            raise UnknownTeamError(
                f"Retrosheet uses the team code {code!r} in {season}, which {TEAMS_FILE} doesn't list. "
                "Add a row for it with MLB's team ID, then run the backfill again."
            )
        return row.team_id

    def knows(self, code: str, season: int) -> bool:
        return self._row(code, season) is not None

    def describe(self, code: str, season: int) -> TeamRow:
        row = self._row(code, season)
        if row is None:
            self.team_id(code, season)  # raises the friendly error
        assert row is not None
        return row

    def code_for(self, team_id: int, season: int, seen: dict[int, str] | None = None) -> str:
        """The Retrosheet code for an MLB team ID, for building game IDs from MLB's data.

        `seen` holds the codes Retrosheet really used that season, which settle a team with
        two possible codes (like OAK or ATH for the A's from 2025).
        """
        if seen and team_id in seen:
            return seen[team_id]
        rows = [r for r in self.rows if r.team_id == team_id and r.first_season <= season <= r.last_season]
        if not rows:
            later = [r for r in self.rows if r.team_id == team_id and r.first_season <= season]
            rows = sorted(later, key=lambda r: r.last_season)[-1:]  # a new season: the latest code we know
        if not rows:
            raise UnknownTeamError(f"MLB team ID {team_id} isn't in {TEAMS_FILE}. Add a row for it.")
        return rows[0].retro_code  # with two possible codes, the one listed first in the file


    def short_name(self, team_id: int, season: int) -> str:
        """A team's short name for messages, like (111, 2026) -> "Red Sox" (the latest name for a new season)."""
        rows = [r for r in self.rows if r.team_id == team_id and r.first_season <= season <= r.last_season]
        if not rows:
            rows = sorted((r for r in self.rows if r.team_id == team_id), key=lambda r: r.last_season)[-1:]
        if not rows:
            return f"team {team_id}"
        row = rows[0]
        return row.short_name or row.name.split()[-1]


def name_key(name: str) -> str:
    """A team name with only its letters, in lower case: 'St.Louis Cardinals' -> 'stlouiscardinals'."""
    return "".join(ch for ch in name.lower() if ch.isalpha())


class TeamNames:
    """Finds MLB team IDs from the names odds sources use, like 'St.Louis Cardinals' or 'Athletics'.

    A name matches a team's full name in data/static/teams.csv (any season, so 'Cleveland
    Indians' still works), ignoring spaces, dots and case. Otherwise its last one or two
    words are tried, when they belong to only one team ('LA Angels' -> 'angels'; but 'Sox'
    alone fits two teams, so it never matches).
    """

    def __init__(self, codes: TeamCodes) -> None:
        self.full: dict[str, int] = {}
        endings: dict[str, set[int]] = {}
        for row in codes.rows:
            self.full[name_key(row.name)] = row.team_id
            words = row.name.split()
            for size in range(1, len(words)):
                endings.setdefault(name_key(" ".join(words[-size:])), set()).add(row.team_id)
        self.endings = {key: next(iter(ids)) for key, ids in endings.items() if len(ids) == 1}

    @classmethod
    def load(cls, root: Path) -> TeamNames:
        return cls(TeamCodes.load(root))

    def team_id(self, name: str) -> int | None:
        """The MLB team ID for a name, or None if it fits no team (or more than one)."""
        key = name_key(name or "")
        if not key:
            return None
        if key in self.full:
            return self.full[key]
        words = name.split()
        for size in (2, 1):
            if len(words) >= size:
                ending = name_key(" ".join(words[-size:]))
                if ending in self.endings:
                    return self.endings[ending]
        return None
