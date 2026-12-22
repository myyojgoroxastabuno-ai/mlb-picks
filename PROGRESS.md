# Progress

**Working now:** Claude (cloud session for Myyo), since 11:30 AM Tue 22 Dec, Manila

## Current phase: Phase 6, the daily pipeline, updates and results

The full steps are in [phases/phase-6.md](phases/phase-6.md). Each step is ticked with a one-line note once it's built, tested, committed and pushed.

- [ ] 1. `results` (about 2:00 PM Manila, after the US day ends): add yesterday’s box scores through the same internal format as Retrosheet, grade yesterday’s picks (win, loss, push or void), update the bankroll, streaks and stop rules, and record closing prices and CLV for picks, leans and the book prices I logged.
- [x] 2. `daily` (3:00 PM): health check, today’s games and probable starters, the weather forecast, odds, features, predictions from the frozen model, the blend, picks, price checks and leans. Save a snapshot of each pick’s and lean’s exact features, odds and model version. Note: src/pipeline/daily.py with sources.py, ledger.py and tables.py: one run a date (a repeat shows the saved picks; only a blocked day is retried), games left out when not scheduled, started, TBD or unpriced; the frozen model's chances from games before today, the blend, the money rules and leans; every 3 PM chance, pick, price check, parlay, lean and a snapshot of each one's features, odds and versions saved in one transaction; --date replays go to data/replay.db. Tests replay a made-up day end to end.
- [ ] 3. `update` (every hour from 9:00 PM to 10:00 AM): re-run a game if a starting pitcher changes or the game is postponed, and mark each pick “still good”, “changed” or “cancelled”. Lineup checks wait for version 2.
- [x] 4. `closing`: group the day’s games into at most 4 waves by start time (setting) and take one odds snapshot 5 minutes before each wave’s first game, filtered by start time so it covers only that wave; store each snapshot’s time. These are the closing prices for CLV. Run it every 15 minutes from 10:30 PM to 10:30 AM; it calls the API only when a wave is due. Note: src/pipeline/closing.py: every scheduled game's closing price, in at most 4 waves by start time (the closest waves join), each taken 5 minutes before its first game with one call read only for its games; a run waits for a wave due before the next run; waves slept through are taken together; a left-out game is retried only in a wave of its own; picks and leans may get a 5th wave; DH game 2 TBD = game 1 + 210 min; the 3 PM report names games outside the scheduled runs. Replays use the stored closing odds.
- [x] 5. Odds budget: under 400 credits a month (setting). At 3 PM, one call covers the whole slate, moneyline and totals, naming Pinnacle plus up to 9 other books: 2 credits. Call a single game again only for a pick that needs a re-check. Count credits from the response headers and stop before the limit; if credits run short, keep closing prices for picks and leans first. Note: src/data/odds_live.py: one 3 PM call for the slate (Pinnacle plus 9 books, moneyline and totals, 2 credits), closing waves and single-game re-checks; median prices and no-vig chances per game; our own monthly count stays within 400, essential calls (3 PM and waves with picks or leans) keep a reserve, and the counter refuses before sending. A fake 31-day month tops out at 400 with every essential call kept.
- [ ] 6. My book’s price: every pick and price check shows the lowest odds worth taking. When I send my book’s price with `/odds` (Phase 7), recompute the edge and stake, log the price so the results job can measure its CLV, and turn a price check into a strong pick if the edge reaches 3%.
- [ ] 7. The parity test: parse 20 games from 2026 both from Retrosheet and from the MLB Stats API, and require identical features.
- [ ] 8. Windows Task Scheduler for the four jobs, with “Wake the computer to run this task” and “Run task as soon as possible after a scheduled start is missed” turned on, and the laptop plugged in on game nights. If `daily` hasn’t run by 3:30 PM, the next job sends me a missed-run alert.

**Done when** (copied from the phase file)

- [ ] Replays of 3 past days run end to end, and the picks, price checks and leans look sensible.
- [ ] The parity test passes on 20 games from 2026.
- [ ] Task Scheduler runs the jobs on my laptop, and credit use stays inside the budget.
- [ ] **Partner check:** first-pitch times are right in Manila time for a night game and a game after midnight, and two runs of `daily` leave no duplicate picks.

## Phase 5, the blend, betting rules, backtest and gate: built, waiting for the checks

The full steps are in [phases/phase-5.md](phases/phase-5.md). All 10 steps are built, run on the real data in the cloud and pushed (PR #4).

- [x] 1. `odds.py`: implied probability (1 ÷ decimal odds), fair probabilities with the bookmaker’s margin (“vig”) removed, and American to decimal odds. Note: Implied chance, the bookmaker's margin, no-vig chances, American odds and the reference haircut, re-using Phase 2's formulas.
- [x] 2. `blend.py`: fit result \~ logit(market no-vig chance at 3 PM) + logit(model) on the development seasons with odds (2021–2025), and report the model’s weight with its 95% range (success criterion 3). The blended chance uses these weights, stored as settings. Note: Fitted by maximum likelihood on the walk-forward chances and the stored odds; criterion 3 read season by season; `python manage.py blend` writes reports/blend_<version>.md and `--save` writes [blend] (refused during the paper test). Design rules for all of Phase 5 are in docs/decisions.md, written before any real result.
- [x] 3. `edge.py`: edge = blended chance × decimal odds − 1. Example: 0.53 × 1.95 − 1 = 0.0335, a 3.35% edge. Minimum odds worth betting = (1 + edge threshold) ÷ blended chance. Example: 1.03 ÷ 0.53 = 1.94. Until I enter my book’s price, use the reference price made 3% worse (setting). Note: Edge, exact and shown minimum odds (1.9434 shows as 1.95, rounded up so the shown price always clears 3%), the price to use, and an Offer: one side at a price, with its CLV.
- [x] 4. `stakes.py`: fixed mode, 1% of the starting bankroll, rounded to the nearest 10 PHP and respecting the book’s minimum bet (setting). Kelly mode waits for version 2. Note: 1% of the starting bankroll to the nearest 10 PHP (halves up), never below money.min_bet_php; the parlay the same; the daily cap is 6% of the current bankroll; Kelly is refused until version 2.
- [x] 5. `rules.py`: choose the day’s picks: edge at least 3%, best edges first, at most 3; two picks on one game only if each is strong alone; total stakes at most 6% of the bankroll; no pick if a starting pitcher is unknown, the health check failed or the system is paused. Then the price checks: the 3 leans with the biggest edges that aren’t strong picks yet, each with its minimum odds. Then the parlay: on a day with 2 or more strong picks from different games, at most one, priced at the legs’ odds multiplied, with a 1% stake inside the 6% daily cap, tracked separately. Note: plan_day(): strong picks (edge >= 3%, best first, at most 3 a day and 2 a game, within the 6% cap; none while paused, without starters or with a failed health check), 3 price checks with their minimum odds, and one parlay of the best pick per game.
- [x] 6. `leans.py`: log every shadow lean (see the Brief’s money rules) with its 3 PM and closing no-vig chances, and its CLV. Note: find_leans(): the side where the model's own chance beats the market's 3 PM no-vig chance by 1 point or more, at most one a game and market, with CLV = close - 3 PM; a new leans table in live.db (log once, close later); backtests keep theirs in memory.
- [x] 7. `risk.py`: track the bankroll, its drop from the start and the losing streak. 25% below the start pauses all picks; 5 losses in a row pause picks until I finish a self-review. Note: Risk tracks the bankroll, its high point and biggest drop, and the losing streak of single picks in first-pitch order; stop 1 fires at exactly 7,500 PHP (25% below 10,000), stop 2 at exactly 5 losses, each tested at the edge.
- [x] 8. `backtest.py`: replay each development season with odds day by day (picks, leans, stakes, results, bankroll). Price every bet at the 07:00 UTC price (the 2025 set’s opening price stands in for 2025) made 3% worse, and measure CLV against the closing price where we have one (2025). Report the parlay on its own. Compare with flat-betting baselines (always the home team, always the favorite). Report bets, win rate, profit in PHP and units, ROI, biggest drop, longest losing streak, CLV, and results by bet type and edge size. Add a luck check: a likely range for ROI (for example “ROI 4%, likely between −4% and +12%”), and explain why 150 bets can’t prove a strategy works and why CLV gives a faster, more reliable signal than profit. Note: `python manage.py backtest` replays each development season with odds day by day (monthly blend refits on earlier games only, the money and stop rules, real results, CLV against the close), with flat baselines, edge buckets, worse-price what-ifs, a luck check, bankroll charts and every bet in a CSV. Tested on a tiny season worked out by hand.
- [x] 9. `gate.py`: the go-live gate from the Brief’s success criteria. It prints PASS or NOT YET, and for each bar the number, its 95% range and the bar itself. Profit is shown with its range but never decides. On NOT YET, it points to the stop-and-rethink checklist in Part C. I make the final call. Note: `python manage.py gate` prints PASS or NOT YET with each bar's number, 95% range and bar, profit with its range (never deciding), and points to Part C on NOT YET; it rehearses on the backtest until Phase 6 logs paper-test data, where (b) and parts of (d) can't be measured, so NOT YET by design.
- [x] 10. The final exam: `python manage.py train --final` trains on 2015–2025, then runs the model, the blend and the backtest once on 2026 and reports the results as they are. After that, nothing is tuned again until the paper test ends. Note: No retraining, as written in docs/decisions.md first: the candidate was already trained through 2025. The model part ran once on all 2,469 games of 2026: log loss 0.6825 against Elo with starters' 0.6814, so criterion 2's 2026 part is not met (reports/final_exam_ml-20261221-1.md). By Myyo's choice, the blend and backtest part runs once, with the same command, when the paid month brings 2026's odds.

**Done when** (copied from the phase file)

- [ ] The blend report gives the model’s weight with its 95% range (success criterion 3), in plain words. (`reports/blend_ml-20261221-1.md`: +0.229, range -0.285 to +0.744, so criterion 3 can't tell yet and the paper test decides.)
- [ ] A plain-language backtest report exists for every season with odds, compared with the baselines and, for 2025, the closing odds. (`reports/backtest_2026-12-22.md`: 2025 is the only season with odds until the paid month.)
- [ ] The 2026 final exam ran once, and its results are reported as they are. (The model part ran once: `reports/final_exam_ml-20261221-1.md`, not met. The market part runs once when 2026's odds are bought.)
- [ ] `python manage.py gate` works on backtest data. (`reports/gate_2026-12-22.md`: NOT YET by design, since (b) and part of (d) need the paper test.)
- [ ] **Partner check:** the worked examples match a calculator, and the stop rules fire at exactly 25% and 5 losses. (README, "Partner checks for Phase 5".)

## Phase 4, the models: moneyline built, waiting for the laptop checks; totals in week 10

The full steps are in [phases/phase-4.md](phases/phase-4.md). Steps 1 to 6 (moneyline) are built, run on the real history in the cloud and pushed (PR #3). Step 7 (totals) is planned for week 10, after Phase 7.

- [x] 1. Moneyline now: the chance the home team wins. Totals come in step 7. Other bet types wait for version 2. — Moneyline built; totals wait for step 7.
- [x] 2. `train.py`: walk-forward testing. For each season from 2019 to 2025 (2020 shown but not counted), train only on earlier seasons, then test on that season; never shuffle games. Tune with a fixed grid of at most 20 settings, chosen on the last season of each training window, never on the test season. Small, fast models. Nothing reads 2026 until `python manage.py train --final` at the end of Phase 5. — Built and run on real data (about 70 seconds): 16 LightGBM and 4 logistic settings, tuned on S-1; `windows()` checks every range, and the dataset's query leaves 2026 out.
- [x] 3. `calibrate.py`: isotonic or sigmoid calibration on a later slice of the training data (tell me which and why), with a reliability chart of predicted chance against what actually happened. — Sigmoid: 2 numbers can't overfit one season of near-coin flips, where isotonic steps would. Charts are in the report. On real data it slightly hurt in 5 of 7 seasons (see Notes).
- [x] 4. `explain.py`: the top 3 reasons for each prediction from LightGBM's built-in SHAP contributions (or the logistic regression's weight × value, if it wins), filled into the Phase 3 templates. — 2 or 3 reasons a side, with the other team's number in brackets; `python manage.py predict --date 2025-07-04` shows them.
- [x] 5. `baselines.py` and `metrics.py`. Baselines: always the home team, the Pythagorean win rate, Elo with a starting-pitcher adjustment, a logistic regression on about 10 features, league-average runs so far that season (for totals), and the market's own no-vig chance at 3 PM, the toughest test. Metrics, each explained in one plain line: log loss with a 95% paired-bootstrap range against each baseline, Brier score, accuracy, calibration error and the average miss in runs. Show results by season, by month (April on its own) and by team. Keep LightGBM only if it beats the logistic regression; otherwise the logistic regression becomes the model. — All moneyline baselines (league-average runs comes with totals); the market only for 2025 until the paid month. The logistic regression won, so it is the model.
- [x] 6. `registry.py` and `predict.py`: a registry in `models/registry.json` (version, training dates, features, metrics, file and status), and the commands `train`, `models`, `promote <version>` and `rollback`. Promotion follows the Brief: never during the paper test, and afterwards only when a challenger beats the live model's logged predictions on the latest 1,000 games. — Plus `predict --date` and a `predictions` table in `live.db`. The candidate `ml-20261221-1` is saved, not promoted.
- [ ] 7. Totals, in week 10 after Phase 7: expected runs for each team, turned into over and under chances for any line with a negative binomial distribution whose spread is fitted on past seasons. Leave 7-inning games out, check it against the 2025 market totals, then rerun the Phase 5 blend, backtest and 2026 exam for totals.

**Done when** (copied from the phase file)

- [ ] The moneyline model meets success criterion 2 against Elo with a starting-pitcher adjustment, or the report says plainly that it doesn't. (The report says plainly that it doesn't: gain +0.0007 a game, 95% range -0.0004 to +0.0018, better in 4 of 6 seasons.)
- [ ] LightGBM is kept only if it beats the logistic regression; otherwise the logistic regression is the model. (The logistic regression is the model: 0.6748 against 0.6754.)
- [ ] The report compares the model with the market honestly, by season, month and team, with reliability charts. (`reports/model_report_ml-20261221-1.md`; the market only for 2025 until the paid month.)
- [ ] I read the report and asked about anything I didn't understand.
- [ ] Partner check: the date ranges in the walk-forward code never let a test season, or 2026, into training or tuning. (README, "Partner checks for Phase 4".)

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
- Myyo asked for Phases 2 to 7 to be built in the cloud session ("do as much phases as you can"), then on Dec 21 said "Stop at phase 4, or until usage ends", and at 12:11 AM on Dec 22 "Continue where you left off": Phase 5 was built in the cloud that night. PR #2 (Phases 2, 3 and the start of 4) was merged on Dec 21 and PR #3 (the rest of Phase 4) at 12:12 AM on Dec 22; Phase 5 is on PR #4, same branch `claude/project-thread-copzuw`. Phase 6 waits for Myyo's go.
- **Phase 4's first result** (`reports/model_report_ml-20261221-1.md`): the logistic regression is the model (log loss 0.6748; LightGBM 0.6754; Elo with starters 0.6755; always-home 0.6913). Success criterion 2 is not met: the gain over Elo with starters is +0.0007 a game, range -0.0004 to +0.0018. On 2025 the market's opening price (0.6773) was sharper than the model alone (0.6796), as expected; Phase 5's blend tests whether the model adds anything to the market (criterion 3). The sigmoid calibration slightly hurt in 5 of 7 seasons; the design stays as pre-registered, and any change is a new model with a decisions row first.
- **The 2026 final exam's model part ran once** (12:57 AM Dec 22, `reports/final_exam_ml-20261221-1.md`): on all 2,469 games, log loss 0.6825 against Elo with starters' 0.6814, so criterion 2's 2026 part is not met (as Myyo chose, the market part runs once when the paid month brings 2026's odds: `python manage.py train --final` again). 2026 is now open to every command.
- **Phase 5's first real results** (`reports/blend_ml-20261221-1.md`, `reports/backtest_2026-12-22.md`, `reports/gate_2026-12-22.md`): the blend's model weight is +0.229 with a range from -0.285 to +0.744, so criterion 3 can't tell yet and the paper test decides. The weights are in `[blend]` (fitted on 2025 only, until the paid month). The 2025 backtest made +6.6% ROI on 188 picks, but its range (-10.3% to +22.7%) and the picks' CLV (-0.14%) show no proof yet; shadow leans' CLV was +0.73 points with a range above zero. The gate rehearsal says NOT YET by design.
- **Seen in the exam, worth deciding before the paper test:** the model gave home teams 54.7% on average in 2026 while they won 52.9%. It was calibrated on 2025, when home teams won 54.3%, and the blend's intercept (+0.077) comes from the same season: on 2025's games the blend sat 1.45 points above the market for home teams, and 185 of the backtest's 188 strong picks were home teams. Fitting the blend on 2021–2025 after the paid month would spread that over five seasons. Any change is a model change: a dated row in `docs/decisions.md` first, before the paper test starts.
- **For Phase 6:** the gate's real data comes from the paper test (shadow leans in the `leans` table, my book's prices from `/odds`, the on-time share and closing prices from `job_runs` and the odds table). The blend's `[blend]` weights and the model stay frozen for the whole paper test (`blend --save` and `promote` refuse while it runs). `money.min_bet_php` (10 PHP) is a guess: check ArenaPlus's real minimum.
- The cloud session can reach Retrosheet, the MLB Stats API, Open-Meteo's Previous Runs API and Hugging Face (allowed on Dec 21), but not Telegram, The Odds API or Open-Meteo's regular forecast, so every Telegram and Odds API step is checked on the laptop. The weather health check and the live picks use the Previous Runs API's day-1 values (see `docs/decisions.md`).
- Phase 1's code is built and tested on made-up samples in each source's real layout, and on real data: on Dec 21 the cloud session could reach Retrosheet and MLB (not the Chadwick register), ran the full backfill (all 28,102 games from 2015 to 2026, every season OK, stopped halfway and resumed cleanly, a third run finished in 3 seconds) and compared MLB's box scores with Retrosheet on 30 games. What that run found and fixed is in `docs/decisions.md` (the rows after "After the first real backfill"). The laptop still needs its own run, because the database isn't in Git.
- Rows to double-check in `data/static/parks.csv`: Fort Bragg Field, London Stadium and Bristol Motor Speedway (see their notes).
- The master prompt changed on Dec 21 (parlays are in version 1; no ArenaPlus email). `docs/master-prompt.md`, `AGENTS.md`, the phase files and `[money.parlay]` in the settings match it.

## Finished phases

None yet.
