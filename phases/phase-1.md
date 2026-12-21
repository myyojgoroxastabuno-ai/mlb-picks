**PHASE 1: HISTORICAL GAMES, PLAYERS AND BALLPARKS**

**Goal:** Store every MLB regular-season and postseason game from 2015 to 2026 with final scores, runs by inning (needed for F5 and first-inning bets), starting pitchers, batting orders, every player’s batting and pitching line, and the ballpark.

**Inputs:** Retrosheet files (game logs, box scores, event files or their CSV versions: pick the easiest complete option and tell me why; 2026 is already published); the MLB Stats API for official game IDs (gamePk), teams and venues; the Chadwick Bureau register (open data) to link Retrosheet, MLB and Statcast player IDs.

**Build**

1. Read each source’s terms and summarize them in `docs/decisions.md`. Put a Chadwick Bureau credit and this Retrosheet notice in the README: “The information used here was obtained free of charge from and is copyrighted by Retrosheet. Interested parties may contact Retrosheet at www.retrosheet.org.”
2. `src/data/retrosheet.py`: download and parse 2015 to 2026, keeping the game type and doubleheader number. Cache raw files in `data/raw/` so nothing downloads twice.
3. `src/data/mlb_api.py`: a small, polite client with pauses, retries and a disk cache. It converts MLB box scores into the same internal tables as Retrosheet, so history and live data share one format.
4. `src/data/players.py`: the player ID map from the Chadwick register.
5. `src/data/parks.py`: one row per venue, not per team, because teams move (the A’s have played in Sacramento since 2025, and the Rays played 2025 at Steinbrenner Field before returning to Tropicana Field). One-off sites, such as London, Tokyo, Mexico City and Rickwood Field, count as neutral parks. Store coordinates, elevation, roof type (open, retractable or dome) and the compass direction from home plate to center field. If no source gives that direction, make a small `data/static/parks.csv` and tell me which rows to double-check.
6. Link each Retrosheet game to its gamePk by date, home team and doubleheader number, and list any that don’t match.
7. `src/data/checks.py`: about 2,430 regular-season games in a normal season (898 in 2020), no duplicates, runs by inning that add up to the final score, two starting pitchers and two lineups per game, and each game’s scheduled innings (7-inning doubleheaders in 2020 and 2021).
8. `src/data/backfill.py`, run as `python manage.py backfill --from 2015 --to 2026`, which resumes if it stops halfway.

**Outputs:** tables `games`, `linescores`, `team_games`, `batting_lines`, `pitching_lines`, `lineups`, `players`, `teams`, `venues` and `id_map`; a data report (games per season, missing values, anything odd); every table and column explained in `docs/data_dictionary.md`.

**Tests:** parsing small saved samples in `tests/samples/`; runs by inning add up; a second backfill adds no duplicates; a doubleheader and an extra-innings game are stored correctly.

**Done when**

- [ ] The backfill finished for 2015 to 2026 and resumes cleanly after a stop.
- [ ] The data report shows the expected games per season and explains any gap.
- [ ] **Partner check:** three games we pick match mlb.com (score, starters, lineups), and the season counts match the checks above.
