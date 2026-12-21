**PHASE 4: LIGHTGBM MODELS, CALIBRATION, BASELINES AND VERSIONING**

**Goal:** Models that give honest probabilities for moneyline and then totals, beat the baselines in the Brief’s success criteria, and are saved by version so we can roll back.

**Inputs:** Phase 3 features and labels; Phase 2 historical odds where we have them.

**Build** (in `src/model/`; if you know a better approach, explain it simply and let me choose)

1. Moneyline now: the chance the home team wins. Totals come in step 7. Other bet types wait for version 2.
2. `train.py`: walk-forward testing. For each season from 2019 to 2025 (2020 shown but not counted), train only on earlier seasons, then test on that season; never shuffle games. Tune with a fixed grid of at most 20 settings, chosen on the last season of each training window, never on the test season. Small, fast models. Nothing reads 2026 until `python manage.py train --final` at the end of Phase 5.
3. `calibrate.py`: isotonic or sigmoid calibration on a later slice of the training data (tell me which and why), with a reliability chart of predicted chance against what actually happened.
4. `explain.py`: the top 3 reasons for each prediction from LightGBM’s built-in SHAP contributions (or the logistic regression’s weight × value, if it wins), filled into the Phase 3 templates.
5. `baselines.py` and `metrics.py`. Baselines: always the home team, the Pythagorean win rate, Elo with a starting-pitcher adjustment, a logistic regression on about 10 features, league-average runs so far that season (for totals), and the market’s own no-vig chance at 3 PM, the toughest test. Metrics, each explained in one plain line: log loss with a 95% paired-bootstrap range against each baseline, Brier score, accuracy, calibration error and the average miss in runs. Show results by season, by month (April on its own) and by team. Keep LightGBM only if it beats the logistic regression; otherwise the logistic regression becomes the model.
6. `registry.py` and `predict.py`: a registry in `models/registry.json` (version, training dates, features, metrics, file and status), and the commands `train`, `models`, `promote <version>` and `rollback`. Promotion follows the Brief: never during the paper test, and afterwards only when a challenger beats the live model’s logged predictions on the latest 1,000 games.
7. Totals, in week 10 after Phase 7: expected runs for each team, turned into over and under chances for any line with a negative binomial distribution whose spread is fitted on past seasons. Leave 7-inning games out, check it against the 2025 market totals, then rerun the Phase 5 blend, backtest and 2026 exam for totals.

**Outputs:** calibrated moneyline and totals models, and `reports/model_report_<version>.md` with charts and plain results by season, month and team against each baseline.

**Tests:** training never sees test-season games, and nothing reads 2026 before `--final`; probabilities stay between 0 and 1 and both sides add up to 1; calibration doesn’t worsen the Brier score on held-out games; over and under chances add up to 1 at every line; rollback restores the previous model and its exact predictions; a sample game gets 2 or 3 readable reasons.

**Done when**

- [ ] The moneyline model meets success criterion 2 against Elo with a starting-pitcher adjustment, or the report says plainly that it doesn’t.
- [ ] LightGBM is kept only if it beats the logistic regression; otherwise the logistic regression is the model.
- [ ] The report compares the model with the market honestly, by season, month and team, with reliability charts.
- [ ] I read the report and asked about anything I didn’t understand.
- [ ] **Partner check:** the date ranges in the walk-forward code never let a test season, or 2026, into training or tuning.
