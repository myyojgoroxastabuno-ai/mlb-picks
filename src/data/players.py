"""The player ID map, from the Chadwick Baseball Bureau's register.

Retrosheet calls a player by an ID like judga001, and MLB (and Statcast) by a number like
592450. The register lists every ID a player has, so each Retrosheet line can be stored
under the player's MLB ID. It comes as 16 CSV files (people-0.csv to people-f.csv),
downloaded once into data/raw/chadwick/. We keep everyone who has a Retrosheet ID or has
played in MLB; minor leaguers and people from other sports are left out.

The register is open data (Open Data Commons Attribution License): the README credits
the Chadwick Baseball Bureau.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from src.config import Config
from src.data.errors import DataError
from src.data.fetch import Fetcher
from src.data.tables import IdMap

PARTS = "0123456789abcdef"  # the register's 16 people files
NEEDED_COLUMNS = {"key_person", "key_retro", "key_mlbam"}
REGISTER_HELP = "https://github.com/chadwickbureau/register"


class RegisterFormatError(DataError):
    """The register's files aren't shaped the way this code expects."""


@dataclass
class IdMapRows:
    """The register's rows we keep, ready for the id_map table, and anything odd we noticed."""

    rows: list[dict[str, Any]] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    read: int = 0  # rows read from the files, kept or not

    def retro_to_mlb(self) -> dict[str, int]:
        """Retrosheet ID -> MLB ID, for everyone who has both."""
        return {r["retro_id"]: r["mlbam_id"] for r in self.rows if r["retro_id"] and r["mlbam_id"] is not None}


def download_register(fetcher: Fetcher, config: Config, fresh: bool = False) -> list[Path]:
    """The register's 16 people files, downloaded once and then read from data/raw/chadwick/.

    fresh=True downloads them again, to pick up players the register added since.
    """
    paths = []
    for part in PARTS:
        name = f"chadwick/people-{part}.csv"
        if fresh or not fetcher.is_cached(name):
            fetcher.get(config.settings.sources.chadwick_people_url.format(part=part), name, max_age_hours=0)
        paths.append(fetcher.cached_path(name))
    return paths


def _year(value: str | None) -> int | None:
    text = (value or "").strip()
    return int(text) if text.isdigit() else None


def _text(value: str | None, limit: int) -> str | None:
    text = (value or "").strip()
    return text[:limit] or None


def read_register(paths: Sequence[Path]) -> IdMapRows:
    """Read the people files into id_map rows: everyone with a Retrosheet ID or MLB games."""
    out = IdMapRows()
    seen_person: set[str] = set()
    seen_mlbam: dict[int, str] = {}
    seen_retro: dict[str, str] = {}
    for path in paths:
        text = Path(path).read_bytes().decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        columns = {(c or "").strip() for c in reader.fieldnames or []}
        missing = NEEDED_COLUMNS - columns
        if missing:
            raise RegisterFormatError(
                f"{Path(path).name} has no column {', '.join(sorted(missing))}. The Chadwick register may have "
                f"changed its files; see {REGISTER_HELP}"
            )
        for row in reader:
            out.read += 1
            person = (row.get("key_person") or "").strip()
            retro = _text(row.get("key_retro"), 8)
            mlbam_text = (row.get("key_mlbam") or "").strip()
            mlbam = int(mlbam_text) if mlbam_text.isdigit() else None
            played_first = _year(row.get("mlb_played_first"))
            if not person or not (retro or (mlbam is not None and played_first is not None)):
                continue  # not an MLB player
            if person in seen_person:
                out.problems.append(f"register person {person} is listed twice; the second listing is left out")
                continue
            seen_person.add(person)
            if mlbam is not None and mlbam in seen_mlbam:
                out.problems.append(f"MLB ID {mlbam} belongs to both {seen_mlbam[mlbam]} and {person}; "
                                    f"{person} keeps no MLB ID")
                mlbam = None
            if retro and retro in seen_retro:
                out.problems.append(f"Retrosheet ID {retro} belongs to both {seen_retro[retro]} and {person}; "
                                    f"{person} keeps no Retrosheet ID")
                retro = None
            if mlbam is not None:
                seen_mlbam[mlbam] = person
            if retro:
                seen_retro[retro] = person
            out.rows.append({
                "key_person": person[:8],
                "mlbam_id": mlbam,
                "retro_id": retro,
                "bbref_id": _text(row.get("key_bbref"), 12),
                "fangraphs_id": _text(row.get("key_fangraphs"), 12),
                "name_first": _text(row.get("name_first"), 40),
                "name_last": _text(row.get("name_last"), 40),
                "mlb_played_first": played_first,
                "mlb_played_last": _year(row.get("mlb_played_last")),
            })
    return out


def save_id_map(session: Session, rows: Iterable[dict[str, Any]]) -> int:
    """Replace the id_map table with these rows. Run it inside one transaction."""
    items = list(rows)
    session.execute(delete(IdMap))
    for start in range(0, len(items), 5000):
        session.execute(insert(IdMap), items[start:start + 5000])
    return len(items)


def load_retro_to_mlb(session: Session) -> dict[str, int]:
    """Retrosheet ID -> MLB ID, from the stored id_map table."""
    found = session.execute(
        select(IdMap.retro_id, IdMap.mlbam_id).where(IdMap.retro_id.is_not(None), IdMap.mlbam_id.is_not(None))
    )
    return {retro: mlbam for retro, mlbam in found}
