**PHASE 9: LEARNING LOOP AND FREE CLOUD**

**Goal:** Make the system learn from its results (weekly reviews, and monthly retraining once the paper test is over), then move the daily jobs to the free cloud so picks arrive even when my laptop is off.

**Inputs:** the full system from Phases 0 to 8 on my laptop, my private GitHub repo, and a free Streamlit Community Cloud account.

**Build, part 1: learning loop** (in `src/pipeline/`)

1. `postmortem` (after each results run): give every losing pick a “likely why” from a fixed list: close game or bad luck (lost by 1 run or in extra innings), starter left early (injury or hit hard), bullpen collapse, key hitters missing from the lineup, weather, odds moved against us before the game (negative CLV), the model overconfident in a repeating pattern, or a data problem. Use simple rules on the box score plus my notes, and say how sure each label is.
2. `retrain` (monthly, and never during the paper test), following the Brief’s Model rules: train a challenger on data up to the latest 1,000 games, compare its log loss on those games with the live model’s logged 3 PM predictions, and promote it only if it wins. Then retrain it on everything, keep the old model for rollback, and tell me the outcome on Telegram.
3. `weekly-review`, the mistake review: results, CLV of picks, leans and book prices, this week’s calibration, counts of each “likely why”, my notes, my gut against the model, and suggested rule changes. It only suggests; it never changes settings by itself.

**Build, part 2: free cloud** (explain the setup in `docs/cloud.md`)

1. GitHub Actions in my private repo, one workflow per schedule in `.github/workflows/`. Free accounts include about 2,000 Linux minutes a month for private repos; estimate our use and stay well under it.
2. Schedules use UTC (3:00 PM Manila is 07:00 UTC) and can start late when GitHub is busy, so schedule a little early at odd minutes (for example 06:47 UTC). Run one job at a time (a concurrency group). Secrets go in GitHub Actions secrets, never in files.
3. Split the work: heavy jobs (full history, monthly retraining) stay on my laptop while the cloud runs the light daily jobs with the saved model. Explain the split.
4. Storage: only `data/live.db` moves to the cloud; `data/mlb.db` stays on my laptop. It must survive between cloud runs and be readable by the dashboard. Compare in plain words (a) committing it to the private repo after each run (it stays under 50 MB) with (b) a free hosted database. Recommend one and let me choose.
5. Telegram commands are processed on each scheduled run; pick a run frequency that fits the free minutes. Deploy the dashboard to Streamlit Community Cloud as a private app, or keep it on the laptop if I prefer.
6. Failure alerts: a failed cloud job messages me, and a separate 3:30 PM check sends “Daily picks didn’t run” if the 3 PM job is missing. Back up `data/live.db` weekly to a second place, with a tested way to restore it.

**Build, part 3: relaunch check.** Rerun Phase 7’s launch check with the jobs in the cloud: a full day of picks, updates, closing prices and results arrives with my laptop off, the go-live gate is still scheduled for the end of the paper test, and the README’s “when something breaks” page adds the likeliest cloud problems.

**Outputs:** monthly retraining after the paper test, weekly reviews, picks sent from GitHub Actions with my laptop off, a private cloud dashboard, failure alerts, backups and the README’s cloud pages.

**Tests:** postmortem labels come out right for fake losing picks; a worse challenger is not promoted; retraining refuses to run during the paper test; every secret the code needs is listed in the workflow files (a test reads them); the weekly review renders for a fake week.

**Done when**

- [ ] Picks arrive at about 3 PM Manila from GitHub Actions with my laptop off.
- [ ] Monthly retraining and the weekly review work on a replayed month, and rollback still works.
- [ ] I can open the dashboard privately on my phone.
- [ ] A failure alert reached me (break a secret on purpose, then fix it), and a backup restored cleanly.
- [ ] The relaunch check passed from the cloud.
- [ ] **Partner check:** no secret appears in any committed file, and every workflow time is the right UTC time.
