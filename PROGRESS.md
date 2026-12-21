# Progress

**Working now:** Claude (cloud session for Myyo), since 3:27 PM Mon 21 Dec, Manila

## Current phase: Phase 1, game history

The full steps are in [phases/phase-1.md](phases/phase-1.md). Each step is ticked with a one-line note once it's built, tested, committed and pushed.

- [x] 1. Each source's terms in `docs/decisions.md`; the Retrosheet notice and the Chadwick Bureau credit in the README. Note: Retrosheet: free with its notice; MLB Stats API: individual, non-commercial, non-bulk use only, so we pause and cache; Chadwick register: ODC-By, credit it. The choice of Retrosheet's per-season CSV files, and MLB IDs inside our tables, are dated in `docs/decisions.md`.
- [x] 2. `src/data/retrosheet.py`: download and read 2015 to 2026, keeping game type and doubleheader number, cached in `data/raw/`. Note: Reads each season's zip (cached in `data/raw/retrosheet/`) into our tables, with game type, doubleheader number, scheduled innings and a suspended game's finishing day. Tested on a made-up 2021 sample; the real files get checked once Retrosheet can be reached.
- [x] 3. `src/data/mlb_api.py`: a polite MLB Stats API client with pauses, retries and a disk cache, turning box scores into the same tables. Note: A polite client (pauses, retries, cache in `data/raw/mlb/`) for schedules, box scores, line scores, people, teams and ballparks. `convert_game()` gives the same rows as Retrosheet; a test checks both sources match on the same made-up game.
- [x] 4. `src/data/players.py`: the player ID map from the Chadwick register. Note: Downloads the register's 16 people files once (`data/raw/chadwick/`) and keeps everyone with a Retrosheet ID or MLB games in `id_map`; an ID listed for two people stays with the first and goes in the data report.
- [x] 5. `src/data/parks.py`: one row per ballpark, with location, elevation, roof, the direction to center field and neutral sites. Note: Facts come from MLB's venue list, which gives the direction to center field (`azimuthAngle`), so `data/static/parks.csv` starts empty and only fills gaps the data report names. Neutral parks and neutral-site games are worked out from where teams played.
- [x] 6. Link each Retrosheet game to MLB's game ID (gamePk) and list any that don't match. Note: `src/data/link.py` matches on date, home team and doubleheader number, then three careful fallbacks that each leave a note; it copies gamePk, ballpark, first-pitch time and postseason round, and lists games found in only one source.
- [x] 7. `src/data/checks.py`: game counts, duplicates, runs by inning, starters, lineups and scheduled innings. Note: Checks each stored season for game counts (2,430, or 898 in 2020), duplicates, runs by inning, two starters, two full lineups, batting lines and scheduled innings, and writes problems and notes into a Markdown data report.
- [x] 8. `src/data/backfill.py`: `python manage.py backfill --from 2015 --to 2026`, which resumes after a stop. Note: `python manage.py backfill --from 2015 --to 2026` runs part by part (register, each season's Retrosheet load and MLB link, ballparks), carries on after a stop, adds no duplicates on a second run and writes `reports/data_report_<date>.md`. Also `python manage.py game <ID>` for the partner check.

**Done when** (copied from the phase file)

- [ ] The backfill finished for 2015 to 2026 and resumes cleanly after a stop. (Done in the cloud on Dec 21; repeat on the laptop.)
- [ ] The data report shows the expected games per season and explains any gap. (Every season OK in the cloud run; each gap names its teams.)
- [ ] Partner check: three games we pick match mlb.com (score, starters, lineups), and the season counts match the checks above.

## Phase 0, setup: built, waiting for the laptop checks

All 11 steps are built and pushed (see `LOG.md` and the git history). Its Done when list needs Myyo's laptop and the partner:

- [ ] `phases/` holds all 11 phase prompts, `PROGRESS.md` shows every Phase 0 step ticked, `LOG.md` has its first entry, and /phase and /wrap-up work.
- [ ] `python manage.py doctor` is all green, and "Hello from Project PS5" arrived on my phone.
- [ ] `python manage.py test` passes.
- [ ] Partner check: `secrets.toml` is not on github.com, `.gitignore` covers `data/` and `logs/`, and an environment variable really overrides a setting.
- [ ] Partner check: on their own laptop, my partner cloned the repo and got `doctor` all green using only the README.

## Notes

- Myyo asked for Phase 1 to be built in the cloud session too ("Create the code"), on the same branch, `claude/project-thread-copzuw`, before Phase 0's laptop checks.
- This cloud session can't reach Telegram, Retrosheet or the MLB Stats API yet, so the real download runs on the laptop unless those sites get allowed here.
- Phase 1's code is built and tested on made-up samples in each source's real layout, and on real data: on Dec 21 the cloud session could reach Retrosheet and MLB (not the Chadwick register), ran the full backfill (all 28,102 games from 2015 to 2026, every season OK, stopped halfway and resumed cleanly, a third run finished in 3 seconds) and compared MLB's box scores with Retrosheet on 30 games. What that run found and fixed is in `docs/decisions.md` (the rows after "After the first real backfill"). The laptop still needs its own run, because the database isn't in Git.
- Rows to double-check in `data/static/parks.csv`: Fort Bragg Field, London Stadium and Bristol Motor Speedway (see their notes).
- The master prompt changed on Dec 21 (parlays are in version 1; no ArenaPlus email). `docs/master-prompt.md`, `AGENTS.md`, the phase files and `[money.parlay]` in the settings match it.

## Finished phases

None yet.
