# Progress

**Working now:** Claude (cloud session for Myyo), since 6:01 PM Mon 21 Dec, Manila

## Current phase: Phase 2, weather, odds history and data health

The full steps are in [phases/phase-2.md](phases/phase-2.md). Each step is ticked with a one-line note once it's built, tested, committed and pushed.

- [x] 1. `src/data/weather.py`: a `weather` table with the forecast made the day before each game, for first pitch: temperature, wind speed and direction, how much the wind blows out or in, humidity, rain chance and roof status. Open-Meteo's Previous Runs API from 2024, one request per park per season; earlier games get no weather values; domes get "roof closed" and neutral values; an unknown retractable roof is marked unknown. Note: Open-Meteo's day-1 values (made 24 hours ahead, out before 07:00 UTC for every MLB start time), one download per park per season, kept in `data/raw/open_meteo/`. Open-Meteo keeps no rain chance in its archive, so the table has the forecast rain amount over the first 3 hours. A cloud test run filled all 7,418 games of 2024–2026.
- [x] 2. `src/data/odds_history.py`, part 1: load the free 2025 set (moneyline and totals, opening and closing) into `odds_history` (game, market, side, book, decimal odds, time, and whether it is the opening, 3 PM or closing price). Note: The free set is the market's consensus with each bookmaker's margin taken out (the median of 12 to 17 books): moneyline at the opening and the close, totals lines at both but the over price only at the close. Stored as `consensus` rows, moneyline rows naming the team they back. A cloud test run loaded 19,816 rows covering all 2,477 games of 2025.
- [x] 3. `odds_history.py`, part 2: read The Odds API's terms (may we keep downloaded data for personal use?), the coverage check with the 1-credit discovery calls, and the resumable 07:00 UTC download for 2021–2024 and 2026 with a credit counter that stops before 20,000. Built and tested with fakes, not run: the paid month waits (see Notes). Note: The Odds API's terms (updated Aug 31, 2026) allow storing its data for good and training models on it, but not reselling it. `python manage.py odds-check` asks which games it listed at 07:00 UTC on 5 dates (1 credit each, if the free plan allows it). `backfill-extra --paid-odds` downloads one 07:00 UTC snapshot a day from Pinnacle plus 9 books (20 credits a day, about 18,600 in all), keeps each day in `data/raw/odds_api/` so it never pays twice, and its credit counter stops before 20,000. Tested with a fake API; not run.
- [x] 4. Link every odds row to its game, and report coverage by season and market. Never scrape odds or betting sites. Note: Odds rows link to our games on the date and the two teams (whoever the source lists at home), doubleheaders by start time, and suspended games on the day they ended. `python manage.py backfill-extra` (resumable) adds the weather and the free odds and writes `reports/extra_report_<date>.md` with weather and odds coverage by season and market. Cloud test run: all 2,477 games of 2025 linked; 2025 has moneyline and totals for every regular-season game.
- [x] 5. `src/data/health.py`: for each source, check that it answers, the data is fresh and the values look normal (no negative runs, odds between 1.01 and 50). A failure sends a plain Telegram alert (what broke, what it means, what to do) and turns picks off until it's fixed. Note: `python manage.py health` checks the MLB Stats API, Open-Meteo's forecast, The Odds API (its free list of sports, and the credits left), the stored history (no negative runs, odds between 1.01 and 50, possible weather), the live database's size and Telegram. A failure opens an incident in `live.db`, sends a plain alert and turns off the picks that need that source (weather only turns off totals) until a check finds it working, which sends a second message. `--test-alert` sends a practice alert. In the cloud test, MLB and the history passed.

**Done when** (copied from the phase file)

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
