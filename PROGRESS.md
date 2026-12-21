# Progress

**Working now:** Claude (cloud session for Myyo), since 6:01 PM Mon 21 Dec, Manila

## Current phase: Phase 3, features without future leakage

The full steps are in [phases/phase-3.md](phases/phase-3.md). Each step is ticked with a one-line note once it's built, tested, committed and pushed. Step 1 also builds the shared engine every group uses: it walks through the dates in order and only reveals a game's result after every game of its US date has its features, so nothing can see the future.

- [x] 1. `pitchers.py`: each probable starter's strikeout, walk and home-run rates over his last 5 starts, this season and last season; days of rest; last pitch count; throwing hand; an opener flag if his last 5 appearances averaged under 2 innings. Note: Built with the shared engine (`src/features/timeline.py`: walks the dates in order and reveals a game only after every game of its date has its numbers), the shrinkage helpers and league averages (`shrink.py`) and the feature catalog (`spec.py`). Our sources keep no pitch counts, so "last pitch count" is the batters he faced in his last start. On the real history all 28,102 games got starter features in about 3 seconds.
- [x] 2. `bullpen.py`: bullpen quality over the last 30 days, and tiredness: pitches thrown in the last 1, 3 and 5 days, and whether any of the 3 relievers with the most relief innings in the last 30 days pitched yesterday. Note: Relievers' FIP and runs allowed per 9 innings over the last 30 days, shrunk toward the bullpen's season (which leans on last season early on); batters faced by relievers yesterday and over 3 and 5 days (the stand-in for pitches thrown); and how many of the top 3 relievers pitched yesterday. On the real history it takes about 3 seconds; league averages are now worked out once per batch of games.
- [x] 3. `team_offense.py`: team hitting against the opposing starter's throwing hand over the last 60 days. No player lineups in version 1. Note: wOBA and strikeout rate over the last 60 days in games against starters of today's opposing starter's hand, shrunk toward the team's season and last season against that hand. Team totals include at-bats against relievers, since version 1 has no lineups. About 2 seconds on the real history (2022 wOBA from .26 to .38).
- [x] 4. `team_form.py`: an Elo rating (with home field and margin of victory), run difference over the last 10 and 30 games, home and away splits, rest days, time zones crossed and the Pythagorean win rate. Note: Elo with home field (none at neutral sites), margin of victory and a two-thirds carry-over between seasons; run difference per game over the last 10 and 30 games; the record on today's side (home or road); rest days; time zones crossed in the last 3 days; and the Pythagorean win rate, each shrunk toward half of last season's. On the real history, Elo alone scores a log loss of 0.667 to 0.682 in the development seasons, against about 0.69 for always picking the home team.
- [x] 5. `park_weather.py`: park run factor by venue from earlier games only, shrunk toward neutral by games played; roof and elevation; and, for totals only, the day-ahead temperature and wind out or in. Note: Park factor from the home team's games at the park against its road games over 3 seasons, shrunk toward 1.00 by games played (a one-off site compares with the league); elevation, dome and retractable-roof flags and the neutral-site flag; and, for totals only, the day-ahead temperature, wind out or in and rain (capped at 10 mm), empty before 2024. Real 2023 park factors run from Coors Field (1.20) down to Petco Park (0.91).
- [x] 6. `context.py`: early, mid or late season; postseason; doubleheader; day or night; scheduled innings; and rule-change eras (the 2020 short season, the extra-innings runner from 2020, the 2022 universal DH, the 2023 pitch clock, shift limits and bigger bases, and the 2026 ball-strike challenges). Note: Days since the season's first game and early, mid or late season; postseason; doubleheader game number; day or night; scheduled innings; and flags for the 2020 short season, the extra-innings runner, the designated hitter, the 2023 pitch-clock era and the 2026 ball-strike challenges.
- [x] 7. Shrinkage everywhere: early in a season, blend every starter, bullpen, team-hitting and park number with last season (weights as settings), so 2 games don't count like 30. Note: Every starter, bullpen, team-hitting and team-form number is blended with last season (and the league) by the weights in `[features.shrink]`; the park factor's window covers the 2 seasons before and leans on 1.00. Tests show 2 games count far less than 30, and that setting a weight to 0 turns its shrinking off.
- [x] 8. `build.py`: join everything into a `features` table with the labels (winner, each team's runs and the total), run as `python manage.py build-features --from 2015 --to 2026`, or with `--date` for one day. Umpires, lineups and the labels for other bet types wait for version 2. Note: `python manage.py build-features` builds the `features` table (one row per game with the labels: who won, each team's runs and the total, plus a version fingerprint); `--date` prints a day's table, `--game` every feature of one game with its starters' last 5 starts for the hand check, and `--check-leakage N` rebuilds random games from only what was known and requires an exact match. In the cloud: all 28,102 games of 2015–2026 in 19 seconds, and 12 random real games rebuilt exactly.

**Done when** (copied from the phase file)

- [ ] Features exist for every game from 2015 to 2026. (Done in the cloud on Dec 21: 28,102 games in 19 seconds. Repeat `python manage.py build-features` on the laptop after the backfill.)
- [ ] `python manage.py build-features --date 2026-07-04` prints a readable table for that day. (Done in the cloud: 15 games.)
- [ ] Partner check: the leakage test passes, and one pitcher's "last 5 starts" numbers match a hand calculation. (README, "Partner checks for Phase 3".)

## Phase 2, weather, odds history and data health: built, waiting for the laptop checks

All 5 steps are built, checked on real data in the cloud and pushed (PR #2). Its Done when list needs the laptop and the partner:

- [ ] Every outdoor game from 2024 on has day-ahead weather, and dome games are marked. (Done in the cloud on Dec 21: all 7,418 games of 2024–2026, domes marked. Repeat `python manage.py backfill-extra` on the laptop, about 10 minutes.)
- [ ] The odds coverage report shows moneyline and totals at 3 PM for 2021–2026 (2025 uses the free set's opening prices), and the paid plan is cancelled. (Only 2025 until the paid month is bought; see Notes. In the cloud run 2025 had both markets for every game.)
- [ ] A fake failure reaches my Telegram, and the Open-Meteo credit is in the README. (The credit is in. On the laptop: `python manage.py health --test-alert`.)
- [ ] Partner check: the odds and wind tests use the right math, and 3 games' 3 PM odds match the saved API responses. (README, "Partner checks for Phase 2": until the paid month, the 3 games are checked against the free 2025 file.)

## Phase 1, game history: built, waiting for the laptop checks

All 8 steps are built, checked on real data in the cloud and merged (PR #1). Its Done when list needs the laptop and the partner:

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

- **Paid odds month: waiting.** On Dec 21 Myyo chose to paper-test first ("Lets paper money it first"), so The Odds API's paid month isn't bought. Phase 2 builds its download but doesn't run it, and until then only 2025 has past odds (see `docs/decisions.md`). **Reminder:** once the paper test shows promise (shadow leans' CLV above zero after about 4 weeks), raise the paid month with Myyo again; Myyo said yes to that reminder.
- Myyo asked for Phases 2 to 7 to be built in the cloud session ("do as much phases as you can"), on the branch `claude/project-thread-copzuw`, before the laptop checks of Phases 0 and 1.
- The cloud session can reach Retrosheet, the MLB Stats API, Open-Meteo's Previous Runs API and Hugging Face (allowed on Dec 21), but not Telegram, The Odds API or Open-Meteo's regular forecast, so every Telegram and Odds API step is checked on the laptop. The weather health check and the live picks use the Previous Runs API's day-1 values (see `docs/decisions.md`).
- Phase 1's code is built and tested on made-up samples in each source's real layout, and on real data: on Dec 21 the cloud session could reach Retrosheet and MLB (not the Chadwick register), ran the full backfill (all 28,102 games from 2015 to 2026, every season OK, stopped halfway and resumed cleanly, a third run finished in 3 seconds) and compared MLB's box scores with Retrosheet on 30 games. What that run found and fixed is in `docs/decisions.md` (the rows after "After the first real backfill"). The laptop still needs its own run, because the database isn't in Git.
- Rows to double-check in `data/static/parks.csv`: Fort Bragg Field, London Stadium and Bristol Motor Speedway (see their notes).
- The master prompt changed on Dec 21 (parlays are in version 1; no ArenaPlus email). `docs/master-prompt.md`, `AGENTS.md`, the phase files and `[money.parlay]` in the settings match it.

## Finished phases

None yet.
