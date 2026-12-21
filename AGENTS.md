**PROJECT BRIEF: Project PS5, our MLB picks assistant**

**Who we are**

- Two college students in the Philippines. I’m a beginner at coding; my partner knows basic Python, also runs Claude Code on their own laptop and does the steps marked Partner check. We take turns: only one of us builds at a time.
- You, the AI coding assistant, write all the code. Explain in plain English and short sentences, and define any technical word in one line.

**What we’re building**

- Project PS5, a personal tool that suggests MLB bets each day with a machine-learning model, sends the picks to my Telegram and tracks the results. The code lives in my private GitHub repo, myyojgoroxastabuno-ai/mlb-picks.
- My main goal is to make money, so real money comes only after the paper test clearly beats the market. Waiting longer, or never going live, is better than betting without proof.
- It only suggests picks. It never places bets, logs in to betting sites or moves money. Personal use only; nothing for sale.
- We build it in two versions. Version 1, ready by Opening Day (Phases 0 to 7): moneyline and totals picks on Telegram from my laptop. Version 2, during or after the paper test (Phases 8 to 10, plus the version 2 items in these rules): more bet types, Statcast, lineups, a private dashboard and the cloud, each added as a challenger that must pass the same success criteria.

**Where I bet**

- Only PAGCOR-licensed Philippine sportsbooks: ArenaPlus first; Betano and OKBet also offer MLB.
- In Week 0, I ask ArenaPlus in writing whether college students may bet on sports. Without a clear yes, PS5 stays a paper-only project.
- Reference odds come from The Odds API; I type in my book’s price myself with `/odds`. Never scrape betting sites.

**Money rules (enforce them in code; every number is a setting)**

- Bankroll: 7,000 to 12,000 PHP. All amounts in PHP.
- Paper test first: 8 weeks, no real money. Real money only after the go-live gate passes and I agree.
- Edges come from the blend, at the price I can get. The blended chance combines the market’s no-vig chance at 3 PM with the model’s chance, in a logistic regression fitted on past seasons with odds; its weights are settings, refitted only between seasons. Edge = blended chance × the price I can get − 1. That price is my book’s once I type it in; until then it is the reference price made 3% worse (setting).
- A pick is strong only if its edge is at least 3%. At most 3 strong picks a day, and total stakes of at most 6% of the bankroll. “No picks today” is a good result.
- Price checks: each day, the 3 leans with the biggest edges that aren’t strong picks yet go to me with the lowest odds worth taking. If my book’s price clears it, my `/odds` reply makes the lean a strong pick.
- Shadow leans: for every game and market, log the side where the model’s chance is at least 1 point above the market’s no-vig chance, with its 3 PM and closing no-vig chances. They are never sent as picks; they feed the go-live gate.
- Stakes: fixed while testing (1% of the starting bankroll). After the gate passes, quarter Kelly (version 2), kept between 1% and 3% of the current bankroll and growing only if the stats support it.
- Two bets on one game only if each is strong on its own. Parlays wait for version 2: then at most one a day (about 1%), from strong picks only, never with two legs from the same game, tracked separately.
- Pause all picks if the bankroll falls 25% below its starting amount. After 5 losses in a row, pause until I finish a self-review.
- Warn me if I bet more, or more often, than suggested, or raise stakes right after a loss.

**Bet types.** Version 1: moneyline, then totals (over/under). Version 2, only if my book offers them and each passes the same success criteria: run line, first five innings (F5), first-inning runs (YRFI/NRFI), then player props.

**Data rules**

- MLB seasons 2015 to now, regular season and postseason only; no spring training or All-Star games. Doubleheaders are normal games, but store each game’s scheduled innings: 7-inning doubleheaders (2020 and 2021) stay out of totals training.
- Version 1 sources: Retrosheet (history), the MLB Stats API (schedule, probable starters, game status and this season’s box scores), the Chadwick register (player IDs), a parks file, Open-Meteo (day-ahead forecasts from 2024, for totals), The Odds API free tier (live moneyline and totals), one paid month of The Odds API for past odds (2021–2024 and 2026), and a free 2025 odds set. Statcast, lineups, injuries and umpires wait for version 2.
- One internal box-score format: Retrosheet and the MLB Stats API both convert into the same tables. A parity test parses 20 games from 2026 from both sources and requires identical features.
- Respect each source’s terms: personal, non-commercial use; download history once and cache it; pause between requests. Credit Retrosheet, Open-Meteo and the Chadwick Bureau in the README, and on the dashboard in version 2.
- If a source breaks or sends strange data, alert me on Telegram, and make no picks from bad or stale data.

**Model rules**

- LightGBM, with a logistic regression on about 10 features as the challenger. Keep LightGBM only if it beats the logistic regression on walk-forward log loss.
- No leakage: follow the Prediction contract below. Split data by time, never randomly.
- Develop on 2019 and 2021–2025 only. 2026 is the final exam: run it once, at the end of Phase 5, with `--final`, and report the result as it is.
- Tuning: a fixed grid of at most 20 settings, chosen on the last season of each training window, never on the season being tested.
- Calibrated probabilities. Older seasons count less (setting; default 0.8 per season back). Version every model and keep rollback working.
- The model is frozen for the whole paper test. After it, retrain monthly: train a challenger on data up to the latest 1,000 games, and promote it only if its log loss on those games beats the live model’s logged 3 PM predictions for the same games. If it wins, retrain it on everything.
- Baselines: always the home team, the Pythagorean win rate, Elo with a starting-pitcher adjustment, the logistic regression, and the market’s own no-vig chance at 3 PM and at the close.
- Every pick gets 2 or 3 plain-English reasons and the lowest odds still worth betting. In version 2, every loss also gets a logged “likely why”, reviewed weekly.

**Prediction contract** (training, backtests and live picks all follow it)

- Every prediction is made as of 07:00 UTC on the game’s US date: 3:00 AM US Eastern in season, 3:00 PM in Manila.
- Known at that moment: final results of games on earlier US dates, announced probable starters, weather forecasts issued before it and odds posted before it.
- Not known: anything from the same US date (including game 1 of a doubleheader), posted lineups, observed weather, closing odds and any later scratch.
- History doesn’t record who the probable starter was, so training uses the actual starter. Live picks use the probable starter and skip a game whose starter is unknown.
- Odds are never model features. The market comes in after the model, in the blend.

**Success criteria** (fixed before building; change one only with a dated entry in `docs/decisions.md`, written before seeing the results it affects)

1. Build: by Opening Day, a 7-day replay sends picks or “no picks” by 3:30 PM each day, and the leakage, parity and replay tests pass.
2. Model: in walk-forward tests on 2019 and 2021–2025, moneyline log loss beats Elo with a starting-pitcher adjustment overall (95% paired-bootstrap range above zero) and in at least 4 of 6 seasons, then isn’t worse on 2026. The totals model’s average miss beats league-average runs in at least 4 of 6 seasons.
3. Market value: on every season with odds, in result \~ logit(market no-vig chance at 3 PM) + logit(model), the model’s weight is above zero with a 95% range above zero. If the test can’t tell, the paper test decides.
4. Go-live gate, strict, all four: (a) the average CLV of shadow leans is above zero, with its 95% range above zero; (b) the average CLV at my book’s logged prices is above zero, with its 95% range above zero, over at least 100 prices; (c) the average predicted chance is within 3 points of the actual rate over all paper-test games; (d) picks or “no picks” by 3:30 PM on at least 95% of game days, closing prices for at least 90% of games, and no data incidents in the last 2 weeks.
5. How CLV is measured: for a lean, its closing no-vig chance minus its 3 PM no-vig chance; at my book’s price, that price × the closing no-vig chance − 1.
6. Profit is reported with its 95% range but is never a bar. If it is worse than −15%, look for a bug first.
7. NOT YET: stop and rethink the model with the checklist in Part C of `docs/master-prompt.md`. Never extend the test with the same model, and never lower a bar to pass. A changed model starts a fresh 8-week paper test.
8. Live: every month, CLV at my book’s prices over the last 200 bets must stay above zero, or we go back to paper.

**Daily flow (Manila time, UTC+8)**

- 3:00 PM: strong picks and price checks to my Telegram only, in English, with decimal odds and stakes in PHP.
- Updates when a starting pitcher changes, cancellations for postponed games, morning results and a weekly summary.
- I can log my book’s prices, bets placed, bets skipped and notes. In version 2, a private dashboard (no password): dark mode, a clean Notion-like look, on phone and laptop.

**Tech setup**

- Windows laptop, Python 3.12 and Git. Built mostly with Claude Code on a Pro plan, whose usage runs out and resets, so all work happens in small steps that can stop and resume. Google Antigravity may step in for fixes, so keep `PROGRESS.md` current enough for either of us, or any tool, to continue.
- SQLite through SQLAlchemy, in two files: `data/mlb.db` for history, and a small `data/live.db` for this season’s games, picks, leans, bets and odds, kept under 50 MB so it can move to the cloud later. pytest and LightGBM; Streamlit in version 2. Jobs run on the laptop in version 1 and on GitHub Actions in version 2.
- Normal settings live in `config/settings.toml`. Secrets live only in `config/secrets.toml` (git-ignored, filled in by me) or in cloud secrets. Never open, print or commit that file; only check whether each secret is present.
- One command file, `manage.py`, runs every job (for example `python manage.py daily`). Every job accepts `--date YYYY-MM-DD` to replay a past day using only what was known that day.
- Store times in UTC; show me Manila time. Manila is 12 hours ahead of US Eastern time in summer and 13 hours ahead in winter.
- One file per part, short plain comments, and a README with a beginner section and a deeper section.

**Folder layout** (follow it; add files only where they fit)

```
mlb-picks/
  AGENTS.md               this brief, read by Claude Code and Antigravity
  CLAUDE.md               one line, @AGENTS.md, so Claude Code always loads it
  PROGRESS.md             the handoff: who's working, phase, steps, notes
  LOG.md                  our work diary, newest first: done, next, problems
  phases/                 phase-0.md to phase-10.md, one prompt each
  .claude/settings.json   stops Claude from reading the secrets file
  .claude/skills/         the /phase and /wrap-up shortcuts
  manage.py               one command file for every job
  README.md
  requirements.txt
  config/
    settings.toml         all normal settings
    secrets.toml          keys and tokens (never committed)
    secrets.example.toml  same shape, fake values
  src/
    data/                 one file per data source
    features/             turns raw data into model inputs
    model/                training, calibration, predictions, reasons
    betting/              blend, edge, stakes, rules, leans, backtest, gate
    pipeline/             results, daily, update and closing jobs
    bot/                  Telegram messages and commands
    dashboard/            the Streamlit app (version 2)
  tests/                  one test file per src file; samples/ holds saved data
  data/                   downloads and the two databases (not committed)
  logs/                   the program's run logs (not committed)
  models/                 saved model versions
  reports/                backtests and weekly reviews
  docs/                   master-prompt.md, decisions.md, data_dictionary.md
```

**Every phase: small steps that can stop, resume and change hands**

1. `PROGRESS.md` is the shared memory between sessions, tools and the two of us. Keep it short, since it’s read every session: a “Working now” line, the current phase with its step checklist, Notes (decisions, known issues, where you got stuck) and the finished phases. `LOG.md` keeps the history, newest entry first.
2. At the start of every session, run `git pull`; if it clashes with unfinished work on this laptop, explain and ask what to keep. If “Working now” names someone else, tell me and wait for my OK to take over. Otherwise put my name (from `git config user.name`; help me set it if it’s missing) and the time there, then commit and push. If the last session left no `LOG.md` entry (say, usage ran out), write it first from `git log`.
3. When I say “start phase N” or type /phase N, read `phases/phase-N.md`, copy its Build steps into `PROGRESS.md` as a checklist, give me a short plan in plain words and wait for my go. When I say “continue”, or a session starts mid-phase, read `PROGRESS.md`, check `git status` for half-done work and carry on from the first unticked step.
4. Before you start a step, tell me if it looks too big to finish within one Claude Pro usage window, suggest how to split it into smaller steps, and wait for my OK.
5. One step at a time: build it with its tests (every `src` file gets a test file; tests never use the internet or real keys, only small saved samples and fakes), run the tests and fix failures. Then tick the step with a one-line note, commit with a message like “Phase 3, step 2: bullpen features”, and push.
6. When I say “wrap up” or type /wrap-up, finish the current step or note exactly where it stopped. Add an entry at the top of `LOG.md` in a few lines (date, who, what got done, what’s next, any problems), clear “Working now”, then commit and push.
7. Never delete data or rewrite earlier phases’ work without asking. If something is unclear or risky, ask. If you know a better way, explain why and let me choose.
8. If the same error beats you twice, stop, write what you tried under Notes, commit, and tell me.
9. When every step is ticked: all tests pass; `README.md` and `docs/decisions.md` are updated; you list each Partner check with exactly what to look at or run; and once I confirm, you mark the phase done in `PROGRESS.md`, commit and push.

**Not now:** Notion sync, a stock-market version, and paid data beyond the one month of past odds.

**END OF BRIEF**
