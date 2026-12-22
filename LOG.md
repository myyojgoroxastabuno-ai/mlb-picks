# Work log

Our work diary, newest entry first. Every `/wrap-up` adds an entry at the top, in a few lines: the date, who, what got done, what's next and any problems.

## 2026-12-22 (5:05 PM), Claude (cloud session for Myyo)

- Done: Myyo merged PR #5 (Phase 7) and PR #6, which adds a simple menu: double-click `PS5.bat` (or run `python manage.py menu`) and pick a number. `python manage.py tasks --add` now adds the Task Scheduler entries without pasting. 924 tests pass.
- Next: on the laptop, run `git pull`, double-click `PS5.bat` and choose "Check that everything works". Then do the Phase 7 checks in the README and decide which model to promote before Opening Day.
- Problems: none new.

## 2026-12-22 (4:45 PM), Claude (cloud session for Myyo)

- Done: Phase 7 steps 1, 2, 3, 5 and 6 on PR #5 (step 4 was merged in PR #4). That covers the 3 PM message and the other five message types through an outbox; the alerts; the Telegram commands; the listener (`python manage.py bot`, a 5th Task Scheduler entry); and the launch. The launch is the start date of Wed 24 Mar 2027 for 8 weeks, the gate's verdict sent after the last day, bar 4d counting the message's arrival by 3:30 PM, `launch-check` and `docs/when-something-breaks.md`. 898 tests pass.
- Next: Myyo merges PR #5, then on the laptop runs the Phase 7 checks (README, Partner checks for Phase 7), sends a replayed day to the phone with `--send` and checks a replayed week's summary. Before Opening Day: promote a model, build totals (Phase 4 step 7), and run `python manage.py tasks`.
- Problems: MLB's lockout (since Dec 2, 2026) may move Opening Day. `launch-check` asks MLB each time it runs, and the start date must move with the season. No replayed day found yet with a pick on a rained-out game, which the phone check of a cancellation needs.

## 2026-12-22 (2:20 PM), Claude (cloud session for Myyo)

- Done: Myyo merged PR #4 (Phases 5 and 6 and Phase 7's step 4). Myyo left the home-lean choice to Claude, who removed the blend's home bonus: the decision was written first, then the blend refitted (market weight 0.836, model weight +0.149) and the 2025 backtest rerun (7 strong picks instead of 188, picks' CLV +2.74% instead of -0.14%), on PR #5. Phase 7 step 1 (the 3 PM message) was started. 766 tests pass.
- Next: finish Phase 7 step 1 from where PROGRESS.md's Notes say it stopped, then steps 2, 3, 5 and 6.
- Problems: none. Myyo paused the session at 2:18 PM to switch wifi.

## 2026-12-22 (1:15 PM), Claude (cloud session for Myyo)

- Done: Phase 7's mock-ups, written before any Phase 7 code as the phase file asks: every message type (the 3 PM picks, updates, postponements, results, the weekly summary and alerts), every command reply, the overbetting warnings and 11 choices to confirm, in the Claude Doc "Project PS5: Telegram messages for approval (Phase 7)". The numbers come from the real 2025 replays, including a replayed week (7 to 13 July). Phase 7's steps are in PROGRESS.md.
- Next: Myyo's OK on the mock-ups (or changes), then Phase 7 step 1 (`messages.py`).
- Problems: none new. The replayed week's 21 picks were all home teams too (the home lean, in Notes).

## 2026-12-22 (1:02 PM), Claude (cloud session for Myyo)

- Done: Phase 6 steps 1 to 8, one commit each: the results job (grading, CLV, box scores into the history, the bankroll and stop rules), the 3 PM daily job (picks, price checks, parlay, leans and snapshots, one run a date), the hourly update job (starter changes, postponements), closing odds in up to 4 waves, the odds budget (under 400 credits a month), my book's price (`odds N PRICE`), the parity test on 20 real 2026 games (identical features), and `python manage.py tasks` for Windows Task Scheduler, with one job at a time and the missed-run alert. Real replays of 1 and 2 July and 10 August 2025 ran end to end. 725 tests pass.
- Next: Myyo approves the Phase 7 message mock-ups (Telegram); the Phase 6 partner checks in the README (first-pitch times, no duplicates, Task Scheduler on the laptop); the home-lean decision before the paper test; merging PR #4.
- Problems: the replays found that MLB moves a rained-out game's official date to its make-up day, so the slate dropped the game and its pick would have stayed open (fixed, with a test in MLB's real shape). The cloud copy's history had temporary player IDs (fixed there; the health check now catches it). All 17 replayed picks and price checks were home teams.

## 2026-12-22 (1:15 AM), Claude (cloud session for Myyo)

- Done: Phase 5 steps 1 to 10, one commit each: odds math, the blend (criterion 3 season by season, `blend --save`), edge and minimum odds, fixed stakes, the day's picks, price checks and parlay, shadow leans in `live.db`, both stop rules, the day-by-day backtest with its report, the go-live gate, and the one-time final exam. Real runs: the blend's model weight is +0.229 (range -0.285 to +0.744: can't tell yet) and its weights are in `[blend]`; the 2025 backtest made +6.6% ROI on 188 picks (likely -10.3% to +22.7%), picks' CLV -0.14%, shadow leans' CLV +0.73 points; the gate rehearsal says NOT YET by design. The exam's model part ran once on all 2,469 games of 2026: log loss 0.6825 against Elo with starters' 0.6814, so criterion 2's 2026 part is not met. 588 tests pass.
- Next: Myyo reads the Phase 5 reports and decides about the home lean (see Notes) before the paper test; the Phase 5 partner checks in the README; Phase 6 when Myyo says. The exam's market part runs once when the paid month brings 2026's odds.
- Problems: 185 of the backtest's 188 picks were home teams. The blend's intercept and the model's calibration both come from 2025 alone, a strong home year (54.3%), and in 2026 home teams won only 52.9%. Not changed, since the design was fixed before the results; written up in `docs/decisions.md` and PROGRESS Notes.

## 2026-12-21 (11:30 PM), Claude (cloud session for Myyo)

- Done: Phase 4 steps 1 to 6 (moneyline): the locked dataset, metrics with a paired bootstrap, sigmoid calibration, the baselines and the logistic regression, walk-forward training with every range checked in code, reasons from SHAP values, saved models with `promote` and `rollback`, `predict --date`, and the model report with reliability charts. Ran on the real history in the cloud: the logistic regression won (0.6748 against LightGBM's 0.6754) and is saved as candidate `ml-20261221-1`; success criterion 2 is not met (gain over Elo with starters +0.0007, range -0.0004 to +0.0018). 491 tests pass.
- Next: Myyo reads `reports/model_report_ml-20261221-1.md` and asks about anything unclear; the Phase 4 partner checks in the README; Phase 5 (blend, rules, backtest, gate and the one-time 2026 exam) when Myyo says. Myyo asked to stop after Phase 4.
- Problems: PR #2 was merged while Phase 4 was half done, so the branch was replayed onto `main` and the rest is on PR #3. Calibration slightly hurt on real data (5 of 7 seasons); kept as designed, noted in `docs/decisions.md`.

## 2026-12-21 (late night), Claude (cloud session for Myyo)

- Done: Phase 3 steps 1 to 8, one commit each: the date-by-date walk that keeps the future out, shrinkage with as-of league averages, six feature groups (starters, bullpens, team hitting by hand, team form with Elo, park and weather, context) and `python manage.py build-features` with `--date`, `--game` and `--check-leakage`. In the cloud: features for all 28,102 games in 19 seconds, and 12 random real games rebuilt exactly from only what was known then. 411 tests pass.
- Next: Phase 4 (the model), in the same session and pull request. On the laptop: `python manage.py build-features` after the backfills, then the Phase 3 partner checks in the README.
- Problems: our sources keep no pitch counts, so batters faced stands in for them (see `docs/decisions.md`).

## 2026-12-21 (night), Claude (cloud session for Myyo)

- Done: Phase 2 steps 1 to 5, one commit each, plus the README, decisions, data dictionary and partner checks. In the cloud, `backfill-extra` filled day-ahead weather for all 7,418 games of 2024–2026 and loaded and linked the free 2025 odds set (19,816 rows, all 2,477 games). As a sanity check, the 2025 market's closing home chance averaged 53.2% against 54.3% actual. The Odds API download is built and tested with fakes, not run: Myyo chose to paper-test before buying the paid month. 360 tests pass.
- Next: Phase 3 (features), in the same session and pull request. On the laptop: `python manage.py backfill-extra`, `python manage.py health --test-alert` and the Phase 2 partner checks in the README.
- Problems: Open-Meteo's archive has no rain chance, so we keep the rain amount instead. 75 games have over 10 mm of forecast rain (up to 113 mm); Phase 3 caps it. A warning that turned into a failure didn't stop picks; fixed and tested.

## 2026-12-21 (evening), Claude (cloud session for Myyo)

- Done: Phase 1 steps 1 to 8, one commit each, then a real-data check in the cloud: the full backfill loaded all 28,102 games from 2015 to 2026 with every season OK, and MLB's box scores matched Retrosheet on 30 games apart from four known gaps. Fixed what it found (moved games' home team, Toronto's 2021 home parks, legit 7-inning games, pitchers who never batted, suspended games' dates and parks) and filled 14 parks in `data/static/parks.csv`. 281 tests pass. All on the same branch and pull request.
- Next: merge the pull request, then on the laptop Phase 0's checks, `python manage.py backfill` (5 to 30 minutes), the data report, and Phase 1's partner checks in the README.
- Problems: the Chadwick register wasn't downloaded in the cloud, so the real run used temporary player IDs; the laptop run fetches it. Double-check three rows in `parks.csv` (Fort Bragg Field, London Stadium, Bristol Motor Speedway).

## 2026-12-21, Claude (cloud session for Myyo)

- Done: Phase 0 build steps 1 to 11, one commit each, on the branch `claude/project-thread-copzuw`, with a pull request into `main`. 124 tests pass, and with fake secrets `doctor` is green here except Telegram.
- Next: merge the pull request, `git pull` on the laptop, then the README's beginner guide: Python 3.12 and `.venv`, the secrets file, `python manage.py doctor` until all green, `python manage.py hello`, and a try of `/phase 1` (stop at the plan) and `/wrap-up`. Then the partner checks, and Phase 1.
- Problems: this cloud session can't reach Telegram, so the Telegram line and `hello` are only tested with fakes. The `data/` rule in `.gitignore` also hid `src/data/`; it's fixed, and a test guards it.
