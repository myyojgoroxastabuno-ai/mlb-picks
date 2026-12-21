"""Helpers shared by several test files: the made-up Retrosheet season in tests/samples/.

Import them like this: from tests.helpers import make_retrosheet_zip, sample_player_ids
"""

from __future__ import annotations

import csv
import io
import zipfile
from collections.abc import Callable
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SAMPLES = REPO / "tests" / "samples"
RETROSHEET_SAMPLE = SAMPLES / "retrosheet_2021"
RETROSHEET_FILES = ("gameinfo", "teamstats", "batting", "pitching", "allplayers")
UNLINKED = "seaht001"  # a Seattle batter the made-up ID map doesn't know yet

Rows = list[dict[str, str]]
Edit = Callable[[list[str], Rows], tuple[list[str], Rows]]


def read_sample_csv(name: str) -> tuple[list[str], Rows]:
    """One of the made-up season's CSV files: its column names and rows."""
    with (RETROSHEET_SAMPLE / f"{name}.csv").open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def make_retrosheet_zip(
    folder: Path,
    edit: dict[str, Edit] | None = None,
    prefix: str = "",
    leave_out: tuple[str, ...] = (),
    encoding: str = "utf-8",
) -> Path:
    """Zip the made-up season's CSV files, after any edits, like Retrosheet's season download."""
    path = Path(folder) / "2021csvs.zip"
    with zipfile.ZipFile(path, "w") as archive:
        for name in RETROSHEET_FILES:
            if name in leave_out:
                continue
            columns, rows = read_sample_csv(name)
            if edit and name in edit:
                columns, rows = edit[name](columns, rows)
            text = io.StringIO()
            writer = csv.DictWriter(text, fieldnames=columns, lineterminator="\n", extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
            archive.writestr(f"{prefix}{name}.csv", text.getvalue().encode(encoding))
    return path


def sample_player_ids() -> dict[str, int]:
    """Made-up MLB IDs for every sample player but one, as the Chadwick register would give them.

    tests/samples/mlb/ uses the same IDs, plus 999001 for the unlinked player.
    """
    _, people = read_sample_csv("allplayers")
    ids = sorted({p["id"] for p in people} - {UNLINKED})
    return {retro_id: 900_001 + n for n, retro_id in enumerate(ids)}
