# Progress

**Working now:** Claude (cloud session for Myyo), since 6:01 PM Mon 21 Dec, Manila

## Current phase: Phase 4, the models, calibration, baselines and versioning

The full steps are in [phases/phase-4.md](phases/phase-4.md). Each step is ticked with a one-line note once it's built, tested, committed and pushed. Step 7 (totals) is planned for week 10, after Phase 7.

- [ ] 1. Moneyline now: the chance the home team wins. Totals come in step 7. Other bet types wait for version 2.
- [ ] 2. `train.py`: walk-forward testing. For each season from 2019 to 2025 (2020 shown but not counted), train only on earlier seasons, then test on that season; never shuffle games. Tune with a fixed grid of at most 20 settings, chosen on the last season of each training window, never on the test season. Small, fast models. Nothing reads 2026 until `python manage.py train --final` at the end of Phase 5.
- [ ] 3. `calibrate.py`: isotonic or sigmoid calibration on a later slice of the training data (tell me which and why), with a reliability chart of predicted chance against what actually happened.
- [ ] 4. `explain.py`: the top 3 reasons for each prediction from LightGBM's built-in SHAP contributions (or the logistic regression's weight × value, if it wins), filled into the Phase 3 templates.
- [ ] 5. `baselines.py` and `metrics.py`. Baselines: always the home team, the Pythagorean win rate, Elo with a starting-pitcher adjustment, a logistic regression on about 10 features, league-average runs so far that season (for totals), and the market's own no-vig chance at 3 PM, the toughest test. Metrics, each explained in one plain line: log loss with a 95% paired-bootstrap range against each baseline, Brier score, accuracy, calibration error and the average miss in runs. Show results by season, by month (April on its own) and by team. Keep LightGBM only if it beats the logistic regression; otherwise the logistic regression becomes the model.
- [ ] 6. `registry.py` and `predict.py`: a registry in `models/registry.json` (version, training dates, features, metrics, file and status), and the commands `train`, `models`, `promote <version>` and `rollback`. Promotion follows the Brief: never during the paper test, and afterwards only when a challenger beats the live model's logged predictions on the latest 1,000 games.
- [ ] 7. Totals, in week 10 after Phase 7: expected runs for each team, turned into over and under chances for any line with a negative binomial distribution whose spread is fitted on past seasons. Leave 7-inning games out, check it against the 2025 market totals, then rerun the Phase 5 blend, backtest and 2026 exam for totals.

**Done when** (copied from the phase file)

- [ ] The moneyline model meets success criterion 2 against Elo with a starting-pitcher adjustment, or the report says plainly that it doesn't.
- [ ] LightGBM is kept only if it beats the logistic regression; otherwise the logistic regression is the model.
- [ ] The report compares the model with the market honestly, by season, month and team, with reliability charts.
- [ ] I read the report and asked about anything I didn't understand.
- [ ] Partner check: the date ranges in the walk-forward code never let a test season, or 2026, into training or tuning.

## Phase 3, features: built, waiting for the laptop checks

All 8 steps are built, checked on real data in the cloud and pushed (PR #2). Its Done when list needs the laptop and the partner:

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
