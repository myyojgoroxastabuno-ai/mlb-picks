# Project PS5: MLB picks master prompt

Dec 20, 2026 · @Myyo

## How to use these prompts

This doc builds Project PS5, your MLB picks system, with Claude Code, one phase at a time and at your own pace. **Part A** is the Project Brief, the rules for the whole project. **Part B** has eleven phase prompts, each made of small numbered steps: Phases 0 to 7 build version 1 by Opening Day, and Phases 8 to 10 add version 2 later. **Part C** is the schedule. Phase 0 copies the Brief and the prompts into your repo, so to begin a phase you just type `/phase N`. Claude then finishes and commits one step at a time, so it can stop whenever your Pro usage runs out and pick up exactly where it left off, on your laptop or your partner’s. All 17 extras I suggested are built in, along with the fixes from both reviews, and Google Antigravity can step in for fixes because it reads the same files.

**Once, in Week 0 (Dec 21 to 27)**

1. On your Windows laptop, install [Git for Windows](https://git-scm.com/downloads/win) with the default options, plus [VS Code](https://code.visualstudio.com/) for reading files.
2. Install Claude Code: open PowerShell, run `irm https://claude.ai/install.ps1 | iex`, then check it with `claude --version`. The first time you run `claude`, sign in with your Claude Pro account.
3. Download the repo with `git clone https://github.com/myyojgoroxastabuno-ai/mlb-picks` and sign in to GitHub when asked. On github.com, add your partner under the repo’s Settings → Collaborators.
4. Export this doc as Markdown (⋯ beside its name → Export → Markdown) and save the file in the mlb-picks folder as `master-prompt.md`. Phase 0 turns it into the Brief and the phase files.
5. Create a Telegram bot with @BotFather and get a free key from [The Odds API](https://the-odds-api.com/). Keep the bot token and the key somewhere private until Phase 0.

**Each time you work**

1. In PowerShell, run `cd mlb-picks`, then `git pull`, then `claude`.
2. Starting a phase? Press Shift+Tab until the bottom line says “plan mode on”, then type `/phase 3`, using that phase’s number. For Phase 0 only, type `Read master-prompt.md and start Phase 0`, since the shortcut doesn’t exist yet. Read Claude’s plan, ask about anything unclear, and pick a Yes option once it makes sense; auto-accepting edits saves a lot of clicks.
3. In the middle of a phase? Type `Read PROGRESS.md and continue`.
4. Claude works through the steps one at a time: it builds and tests each one, ticks it in `PROGRESS.md`, then commits and pushes. If it warns that a step looks too big for one usage window, let it split the step. Press Esc to stop it at any time.
5. Before you stop, type `/wrap-up`. Claude writes what got done and what’s next in `LOG.md`, clears the “Working now” line and pushes, so your partner can pull and carry on.
6. When a phase’s steps are all done, your partner does its **Partner check** lines. Once every Done box is ticked, tick its line in Part C.

**Working as two.** You each run Claude Code on your own laptop with your own Claude account (Claude Code needs Pro or higher), so your partner accepts the GitHub invite and does Week 0 steps 1 to 3 too. GitHub carries the code; `PROGRESS.md` and `LOG.md` carry the handoff.

- **One at a time.** Always `git pull` first. Claude puts your name on the “Working now” line of `PROGRESS.md` when you start and clears it when you wrap up, so if you pull and see your partner’s name, check with them first. If `git pull` ever shows an error, paste it into Claude.
- **Handing over.** When one of you runs out of Pro usage, the other pulls, types `Read PROGRESS.md and continue` and tells Claude to take over. A step left half-done just gets redone.
- **What stays off GitHub.** Keys: share the bot token and the Odds API key privately, never through Claude or Antigravity, and each type them into your own `config/secrets.toml`. Data: tests don’t need `data/`; for steps on real data, copy the folder across (a zip on Google Drive or a USB stick) or rerun the download. Run the scheduled jobs on one laptop only, so picks never arrive twice.
- **Partner checks** need someone who reads Python and take about 15 minutes per phase, on github.com (open the latest commit) or side by side. Paste anything that looks wrong into Claude.

**If Claude gets stuck.** After two failed tries at the same error, Claude stops and writes what it tried in `PROGRESS.md`. Open the same mlb-picks folder in Google Antigravity, type `Read PROGRESS.md and fix this error:` followed by the error, and ask it to commit the fix; it reads the Brief from `AGENTS.md` by itself. Back in Claude Code, type `Read PROGRESS.md and continue`. Use one tool at a time.

**When your Pro usage runs out.** After the reset, run `claude` in the mlb-picks folder and type `Read PROGRESS.md and continue`. Claude picks up at the first unfinished step, and nothing is lost, because every finished step is already committed.

- Pro’s allowance refills every five hours, with a weekly cap on top. Type `/usage` to see what’s left and when it resets.
- If the window is still open when the limit hits, just leave it: Claude continues on its own after the reset.
- Before each step, Claude tells you if it looks too big to finish within one usage window and suggests how to split it.
- Type `/model opusplan` once: Opus does the planning in plan mode, and Sonnet, which uses less of your allowance, writes the code. If Sonnet struggles with a hard step, type `/model` and pick Opus for that step.
- If Claude went the wrong way, type `/rewind` (or press Esc twice) to go back to an earlier point instead of spending usage on repairs.
- To make the allowance last, start each phase in a fresh session, type `/clear` before unrelated work, and press Esc as soon as Claude heads the wrong way.
- Run the long downloads in Phases 1 and 2 yourself in a second PowerShell window; ask Claude for the command.

**Tips**

- Never paste a key or token into Claude or Antigravity. Type them into `config/secrets.toml` yourself, in VS Code.
- “Explain this like I’m new to coding” works any time.
- In the prompts, “you” means the AI and “me” means you.
- If you change Part A or a phase here later, paste the changed part to Claude and say “update AGENTS.md to match” or “replace phases/phase-3.md with this”.

**Moving it to Notion.** Click ⋯ beside this doc’s name, choose Export, then pick the Notion copy or Markdown.

**How the system fits together**

*Diagram: Data turns into picks, and every pick passes the money rules first (how the system fits together · 8 parts, 1 results loop)*

Data flows down the left side into picks on your phone; your logs and the results flow up the right side into the results loop, which retrains the model monthly once the paper test is over.

## Part A: Project Brief (saved as AGENTS.md)

Phase 0 saves this part as `AGENTS.md`, plus a one-line `CLAUDE.md` that loads it, so Claude Code and Antigravity both read it at the start of every session.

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
- Reference odds come from The Odds API; I type in my book’s price myself with `/odds`. Never scrape betting sites.

**Money rules (enforce them in code; every number is a setting)**

- Bankroll: 7,000 to 12,000 PHP. All amounts in PHP.
- Paper test first: 8 weeks, no real money. Real money only after the go-live gate passes and I agree.
- Edges come from the blend, at the price I can get. The blended chance combines the market’s no-vig chance at 3 PM with the model’s chance, in a logistic regression fitted on past seasons with odds; its weights are settings, refitted only between seasons. Edge = blended chance × the price I can get − 1. That price is my book’s once I type it in; until then it is the reference price made 3% worse (setting).
- A pick is strong only if its edge is at least 3%. At most 3 strong picks a day, and total stakes of at most 6% of the bankroll. “No picks today” is a good result.
- Price checks: each day, the 3 leans with the biggest edges that aren’t strong picks yet go to me with the lowest odds worth taking. If my book’s price clears it, my `/odds` reply makes the lean a strong pick.
- Shadow leans: for every game and market, log the side where the model’s chance is at least 1 point above the market’s no-vig chance, with its 3 PM and closing no-vig chances. They are never sent as picks; they feed the go-live gate.
- Stakes: fixed while testing (1% of the starting bankroll). After the gate passes, quarter Kelly (version 2), kept between 1% and 3% of the current bankroll and growing only if the stats support it.
- Two bets on one game only if each is strong on its own. At most one parlay a day (about 1%), only from strong picks, never with two legs from the same game, tracked separately.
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

## Part B: Phase prompts

Phase 0 saves each prompt below as `phases/phase-N.md`, so to begin a phase you type `/phase N` instead of pasting. Claude copies the numbered Build steps into `PROGRESS.md` and finishes, tests and commits them one at a time under the Brief’s “Every phase” rules, so the prompts don’t repeat them. Phases 0 to 7 make version 1; Phases 8 to 10 are version 2.

### Phase 0: Setup (week 1)

*For you:* with `master-prompt.md` in the mlb-picks folder, type `Read master-prompt.md and start Phase 0`. Have your bot token and Odds API key ready; Claude asks before it installs anything.

**PHASE 0: SETUP AND FOUNDATIONS**

**Goal:** A working, empty project in the mlb-picks repo that every later phase builds on: settings, secrets, the two databases, time helpers, the /phase and /wrap-up shortcuts, logs, tests and a first Telegram message.

**Inputs:** `master-prompt.md`, this whole plan exported from our doc; its Part A is the Project Brief. The repo is cloned on my Windows laptop and holds only a README. I have Git and Claude Code; Python 3.12 may be missing. My Telegram bot token and The Odds API key are ready, and I’ll type them into the secrets file myself.

**Build**

1. Split `master-prompt.md`: save Part A, the Project Brief, word for word as `AGENTS.md`, and each phase prompt, from its PHASE line to the end of its Done list, as `phases/phase-0.md` to `phases/phase-10.md`. Move the full file to `docs/master-prompt.md`. Create `CLAUDE.md` holding only the line `@AGENTS.md`, `PROGRESS.md` with the “Working now” line and this phase’s steps, and an empty `LOG.md`.
2. Add `.claude/settings.json` with a permissions deny rule for `Read(./config/secrets.toml)`, so you can never read my secrets.
3. Add two short project skills, so either of us can type the shortcuts: `.claude/skills/phase/SKILL.md`, where `/phase N` does what “start phase N” does (the number arrives as `$ARGUMENTS`), and `.claude/skills/wrap-up/SKILL.md`, where `/wrap-up` does what “wrap up” does. Commit them.
4. Check for Python 3.12 and walk me through installing it if it’s missing. Then create the folders, a `.venv` virtual environment, a pinned `requirements.txt` and a `.gitignore` that excludes `config/secrets.toml`, `data/`, `logs/` and `.venv/`.
5. `src/config.py`: load `config/settings.toml` (every number from the money rules and the success criteria, each with a one-line comment) and `config/secrets.toml` (with a committed `secrets.example.toml`). Environment variables override both, for the cloud later. A missing secret gives a clear message naming it and where it goes.
6. `src/timeutil.py`: convert between UTC, US Eastern and Manila time; give each game its “US baseball date”, because Manila is already on the next day for most games; and give each US date its prediction moment, 07:00 UTC (3 PM Manila).
7. `src/logs.py`: plain-English logs to the screen and to `logs/`, one file per day.
8. `src/db.py`: two SQLite databases through SQLAlchemy: `data/mlb.db` for history and a small `data/live.db` for this season’s games, picks, leans, bets and odds. Start `live.db` with a `job_runs` table (job, start, end, status, message).
9. `src/bot/send.py`: send a Telegram message to my chat ID only. Show me how to find my chat ID.
10. `manage.py` with `doctor` (a green or red line each for Python, settings, secrets present, both databases and Telegram), `hello` (sends “Hello from Project PS5”) and `test` (runs pytest).
11. `README.md` (beginner steps: setup, secrets, doctor, tests and the shortcuts) and templates for `docs/decisions.md` (date, decision, why) and `docs/data_dictionary.md`.

**Outputs:** the project skeleton, the /phase and /wrap-up shortcuts, and three working commands: `python manage.py doctor`, `hello` and `test`.

**Tests:** settings load, and a missing secret gives the friendly error; time conversions hold across US daylight-saving changes (a March and a November date), and every US date’s prediction moment is 07:00 UTC; both databases and `job_runs` get created; Telegram sending uses a fake, so tests never message me.

**Done when**

- [ ] `phases/` holds all 11 phase prompts, `PROGRESS.md` shows every Phase 0 step ticked, and `LOG.md` has its first entry, and /phase and /wrap-up work.
- [ ] `python manage.py doctor` is all green, and “Hello from Project PS5” arrived on my phone.
- [ ] `python manage.py test` passes.
- [ ] **Partner check:** `secrets.toml` is not on github.com, `.gitignore` covers `data/` and `logs/`, and an environment variable really overrides a setting.
- [ ] **Partner check:** on their own laptop, my partner cloned the repo and got `doctor` all green using only the README.

### Phase 1: Game history (week 2)

*For you:* this phase fills the database with 12 seasons of games, the base for everything else. The download takes a while; let it finish.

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

### Phase 2: Weather, odds history and data health (week 3)

*For you:* this week you buy one month of The Odds API’s 20K plan ($30, split between you two) for past odds. Claude tells you when the download is done, so you can cancel before it renews. Statcast waits for version 2, so there’s no overnight download.

**PHASE 2: WEATHER, ODDS HISTORY AND DATA HEALTH**

**Goal:** Add day-ahead weather for totals, past odds for the backtest, and health checks that alert me when a source breaks. Statcast and injured-list history wait for version 2.

**Inputs:** the Phase 1 database. Open-Meteo’s Previous Runs API for past day-ahead forecasts (mostly from January 2024; free for non-commercial use, no key, CC BY 4.0 credit). The free 2025 MLB odds set on Hugging Face (CC BY 4.0). One paid month of The Odds API’s 20K plan ($30 for 20,000 credits), which I buy myself: its historical endpoint costs 10 credits per market per region for each snapshot, and MLB history starts June 30, 2020.

**Build**

1. `src/data/weather.py`: a `weather` table with the forecast made the day before each game, for first pitch: temperature, wind speed and direction, how much the wind blows out or in (from the park’s direction), humidity, rain chance and roof status. Use Open-Meteo’s Previous Runs API from 2024; earlier games get no weather values, which the model treats as missing. One request per park per season, not per game. Domes get “roof closed” and neutral values; an unknown retractable roof is marked unknown.
2. `src/data/odds_history.py`, part 1: load the free 2025 set (moneyline and totals, opening and closing) into `odds_history` (game, market, side, book, decimal odds, time, and whether it is the opening, 3 PM or closing price).
3. `odds_history.py`, part 2: read The Odds API’s terms and tell me whether we may keep downloaded data for personal use. Then check coverage on 5 dates with the 1-credit discovery calls, which work on the free plan, and show me the result before I pay. After I upgrade, download one snapshot at 07:00 UTC for every regular-season day of 2021–2024 and 2026, moneyline and totals, naming Pinnacle plus up to 9 other books (one region): about 18,300 credits. Make it resumable, with a credit counter that stops before 20,000, and tell me when it’s done so I can cancel the plan.
4. Link every odds row to its game, and report coverage by season and market. Never scrape odds or betting sites.
5. `src/data/health.py`: for each source, check that it answers, the data is fresh and the values look normal (no negative runs, odds between 1.01 and 50). A failure sends me a plain Telegram alert (what broke, what it means, what to do) and turns picks off until it’s fixed.

**Outputs:** `python manage.py backfill-extra` (resumable), `python manage.py health` and the tables above.

**Tests:** American odds +150 become 2.50 and −200 become 1.50; wind blowing from home plate toward center field counts as blowing out; a game before 2024 gets missing weather, not zeros; the credit counter stops before the limit; a fake broken source sends an alert and blocks picks.

**Done when**

- [ ] Every outdoor game from 2024 on has day-ahead weather, and dome games are marked.
- [ ] The odds coverage report shows moneyline and totals at 3 PM for 2021–2026 (2025 uses the free set’s opening prices), and the paid plan is cancelled.
- [ ] A fake failure reaches my Telegram, and the Open-Meteo credit is in the README.
- [ ] **Partner check:** the odds and wind tests use the right math, and 3 games’ 3 PM odds match the saved API responses.

### Phase 3: Features (week 4)

*For you:* “features” are the numbers the model learns from. This phase’s one big rule: the model must never peek at the future.

**PHASE 3: FEATURES WITHOUT FUTURE LEAKAGE**

**Goal:** One row per game holding the numbers the model learns from, built only from what was known at the prediction moment, 3 PM Manila (see the Prediction contract).

**Inputs:** the Phase 1 and Phase 2 tables.

**Build** (one file per group in `src/features/`)

1. `pitchers.py`: each probable starter’s strikeout, walk and home-run rates over his last 5 starts, this season and last season; days of rest; last pitch count; throwing hand; an opener flag if his last 5 appearances averaged under 2 innings.
2. `bullpen.py`: bullpen quality over the last 30 days, and tiredness: pitches thrown in the last 1, 3 and 5 days, and whether any of the 3 relievers with the most relief innings in the last 30 days pitched yesterday.
3. `team_offense.py`: team hitting against the opposing starter’s throwing hand over the last 60 days. No player lineups in version 1.
4. `team_form.py`: an Elo rating (with home field and margin of victory), run difference over the last 10 and 30 games, home and away splits, rest days, time zones crossed and the Pythagorean win rate.
5. `park_weather.py`: park run factor by venue from earlier games only, shrunk toward neutral by games played; roof and elevation; and, for totals only, the day-ahead temperature and wind out or in.
6. `context.py`: early, mid or late season; postseason; doubleheader; day or night; scheduled innings; and rule-change eras (the 2020 short season, the extra-innings runner from 2020, the 2022 universal DH, the 2023 pitch clock, shift limits and bigger bases, and the 2026 ball-strike challenges).
7. Shrinkage everywhere: early in a season, blend every starter, bullpen, team-hitting and park number with last season (weights as settings), so 2 games don’t count like 30.
8. `build.py`: join everything into a `features` table with the labels (winner, each team’s runs and the total), run as `python manage.py build-features --from 2015 --to 2026`, or with `--date` for one day. Umpires, lineups and the labels for other bet types wait for version 2.

**Leakage rules, the most important part:** follow the Brief’s Prediction contract. Every number uses only games from earlier US dates that were final before 07:00 UTC on this game’s US date, so game 2 of a doubleheader never sees game 1; no season totals from websites, because they include future games; park factors and league averages are rebuilt “as of” each date; odds are never model inputs, because the model forms its own opinion and the market comes in afterwards, in the blend.

**Outputs:** the features table, and every feature explained in `docs/data_dictionary.md` with a sentence template for pick reasons, such as “{team}’s starter struck out {value} of batters over his last 5 starts”.

**Tests:** the leakage test (for random past games, rebuild the features from data available at each game’s prediction moment; they must match the stored row exactly); both games of a doubleheader get the same past; adding later data never changes an earlier game; a rookie with no history gets sensible defaults and a “little data” flag; a one-off venue gets a neutral park factor.

**Done when**

- [ ] Features exist for every game from 2015 to 2026.
- [ ] `python manage.py build-features --date 2026-07-04` prints a readable table for that day.
- [ ] **Partner check:** the leakage test passes, and one pitcher’s “last 5 starts” numbers match a hand calculation.

### Phase 4: Models (week 5)

*For you:* don’t panic if the model is less accurate than the betting market overall; most models are. Phase 5 checks whether it adds anything to the market’s price.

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

### Phase 5: Betting rules and backtest (week 6)

*For you:* this phase answers the big question: does the model add anything to the market’s price, and would the rules have made money in past seasons? Treat a great backtest with suspicion; real results are usually worse.

**PHASE 5: THE BLEND, BETTING RULES, BACKTEST AND GATE**

**Goal:** Blend the model’s chances with the market, turn them into picks, price checks, leans and stakes under the Brief’s money rules, then replay past seasons day by day as if the system had been live.

**Inputs:** Phase 4 walk-forward predictions (each made without seeing its own season), Phase 2 historical odds, and the money rules in `config/settings.toml`.

**Build** (in `src/betting/`)

1. `odds.py`: implied probability (1 ÷ decimal odds), fair probabilities with the bookmaker’s margin (“vig”) removed, and American to decimal odds.
2. `blend.py`: fit result \~ logit(market no-vig chance at 3 PM) + logit(model) on the development seasons with odds (2021–2025), and report the model’s weight with its 95% range (success criterion 3). The blended chance uses these weights, stored as settings.
3. `edge.py`: edge = blended chance × decimal odds − 1. Example: 0.53 × 1.95 − 1 = 0.0335, a 3.35% edge. Minimum odds worth betting = (1 + edge threshold) ÷ blended chance. Example: 1.03 ÷ 0.53 = 1.94. Until I enter my book’s price, use the reference price made 3% worse (setting).
4. `stakes.py`: fixed mode, 1% of the starting bankroll, rounded to the nearest 10 PHP and respecting the book’s minimum bet (setting). Kelly mode waits for version 2.
5. `rules.py`: choose the day’s picks: edge at least 3%, best edges first, at most 3; two picks on one game only if each is strong alone; total stakes at most 6% of the bankroll; no pick if a starting pitcher is unknown, the health check failed or the system is paused. Then the price checks: the 3 leans with the biggest edges that aren’t strong picks yet, each with its minimum odds. Then the parlay: on a day with 2 or more strong picks from different games, at most one, priced at the legs’ odds multiplied, with a 1% stake inside the 6% daily cap, tracked separately.
6. `leans.py`: log every shadow lean (see the Brief’s money rules) with its 3 PM and closing no-vig chances, and its CLV.
7. `risk.py`: track the bankroll, its drop from the start and the losing streak. 25% below the start pauses all picks; 5 losses in a row pause picks until I finish a self-review.
8. `backtest.py`: replay each development season with odds day by day (picks, leans, stakes, results, bankroll). Price every bet at the 07:00 UTC price (the 2025 set’s opening price stands in for 2025) made 3% worse, and measure CLV against the closing price where we have one (2025). Report the parlay on its own. Compare with flat-betting baselines (always the home team, always the favorite). Report bets, win rate, profit in PHP and units, ROI, biggest drop, longest losing streak, CLV, and results by bet type and edge size. Add a luck check: a likely range for ROI (for example “ROI 4%, likely between −4% and +12%”), and explain why 150 bets can’t prove a strategy works and why CLV gives a faster, more reliable signal than profit.
9. `gate.py`: the go-live gate from the Brief’s success criteria. It prints PASS or NOT YET, and for each bar the number, its 95% range and the bar itself. Profit is shown with its range but never decides. On NOT YET, it points to the stop-and-rethink checklist in Part C. I make the final call.
10. The final exam: `python manage.py train --final` trains on 2015–2025, then runs the model, the blend and the backtest once on 2026 and reports the results as they are. After that, nothing is tuned again until the paper test ends.

**Outputs:** `python manage.py backtest --from 2021 --to 2025`, writing `reports/backtest_<date>.md` with a bankroll chart and tables; the blend report with the model’s weight; `python manage.py train --final` for the 2026 exam; and `python manage.py gate`.

**Tests:** edge, minimum odds and vig removal on the worked examples above; with a model weight of zero, the blend gives the market’s own chance; never more than 3 picks a day or a pick below the threshold; at most one lean per game and market; at most one parlay a day, never with two legs from one game; the 25% stop and the 5-loss pause trigger exactly when they should, and not before; a tiny fake season gives the expected profit and CLV; the gate says NOT YET when any bar fails.

**Done when**

- [ ] The blend report gives the model’s weight with its 95% range (success criterion 3), in plain words.
- [ ] A plain-language backtest report exists for every season with odds, compared with the baselines and, for 2025, the closing odds.
- [ ] The 2026 final exam ran once, and its results are reported as they are.
- [ ] `python manage.py gate` works on backtest data.
- [ ] **Partner check:** the worked examples match a calculator, and the stop rules fire at exactly 25% and 5 losses.

### Phase 6: Daily pipeline (weeks 7 and 8)

*For you:* there are no MLB games in February, so this phase is tested by replaying past days with `--date`.

**PHASE 6: DAILY PIPELINE, UPDATES AND RESULTS**

**Goal:** Run the whole day automatically on my laptop: today’s games, probable starters, weather and odds; predictions, picks, price checks and leans; re-checks when a starter changes; closing prices; and grading of results the next day. This phase saves and prints everything; Phase 7 sends it to Telegram.

**Inputs:** everything from Phases 1 to 5. The MLB Stats API (schedule, probable starters, game status, box scores). The Odds API free tier: 500 credits a month; a call costs markets × regions, up to 10 named books count as one region, a call that finds no games is free, and the credits left come back in the response headers. The Open-Meteo Forecast API.

**Build** (jobs in `src/pipeline/`, live data in `src/data/odds_live.py`, `starters_live.py` and `weather_forecast.py`, saved in `data/live.db`; every job accepts `--date`)

1. `results` (about 2:00 PM Manila, after the US day ends): add yesterday’s box scores through the same internal format as Retrosheet, grade yesterday’s picks (win, loss, push or void), update the bankroll, streaks and stop rules, and record closing prices and CLV for picks, leans and the book prices I logged.
2. `daily` (3:00 PM): health check, today’s games and probable starters, the weather forecast, odds, features, predictions from the frozen model, the blend, picks, price checks and leans. Save a snapshot of each pick’s and lean’s exact features, odds and model version.
3. `update` (every hour from 9:00 PM to 10:00 AM): re-run a game if a starting pitcher changes or the game is postponed, and mark each pick “still good”, “changed” or “cancelled”. Lineup checks wait for version 2.
4. `closing`: group the day’s games into at most 4 waves by start time (setting) and take one odds snapshot 5 minutes before each wave’s first game, filtered by start time so it covers only that wave; store each snapshot’s time. These are the closing prices for CLV. Run it every 15 minutes from 10:30 PM to 10:30 AM; it calls the API only when a wave is due.
5. Odds budget: under 400 credits a month (setting). At 3 PM, one call covers the whole slate, moneyline and totals, naming Pinnacle plus up to 9 other books: 2 credits. Call a single game again only for a pick that needs a re-check. Count credits from the response headers and stop before the limit; if credits run short, keep closing prices for picks and leans first.
6. My book’s price: every pick and price check shows the lowest odds worth taking. When I send my book’s price with `/odds` (Phase 7), recompute the edge and stake, log the price so the results job can measure its CLV, and turn a price check into a strong pick if the edge reaches 3%.
7. The parity test: parse 20 games from 2026 both from Retrosheet and from the MLB Stats API, and require identical features.
8. Windows Task Scheduler for the four jobs, with “Wake the computer to run this task” and “Run task as soon as possible after a scheduled start is missed” turned on, and the laptop plugged in on game nights. If `daily` hasn’t run by 3:30 PM, the next job sends me a missed-run alert.

**Rules:** show first pitch in Manila time, including games after midnight; no pick when a starting pitcher is TBD, the health check failed or the system is paused; every job writes to `job_runs` and is safe to run twice.

**Outputs:** four scheduled jobs; picks, price checks and leans saved with their snapshots; graded results with CLV; the parity test; and an odds credit counter.

**Tests:** a full past day replays end to end from saved API responses with no internet (for example `--date 2026-06-15`); running `daily` twice makes no duplicate picks or leans; a pitcher change triggers a re-check; a postponed game cancels its picks; grading covers win, loss, push (a total landing exactly on the line) and void; the closing job calls once per wave and skips empty waves; a fake 31-day month stays under 400 credits; the credit counter stops calls before the limit.

**Done when**

- [ ] Replays of 3 past days run end to end, and the picks, price checks and leans look sensible.
- [ ] The parity test passes on 20 games from 2026.
- [ ] Task Scheduler runs the jobs on my laptop, and credit use stays inside the budget.
- [ ] **Partner check:** first-pitch times are right in Manila time for a night game and a game after midnight, and two runs of `daily` leave no duplicate picks.

### Phase 7: Telegram bot and launch check (week 9)

*For you:* this is the part you’ll use every day, so be picky about how the messages read on your phone. Expect most days to bring price checks rather than strong picks.

**PHASE 7: TELEGRAM BOT AND BET LOGGING**

**Goal:** Send picks, updates, results and alerts to my Telegram, and let me log my book’s prices and what I actually did from my phone. Finish with the launch check for the paper test.

**Inputs:** the Phase 6 picks, updates and results in the database; `src/bot/send.py` from Phase 0.

**Build** (in `src/bot/`; English, decimal odds, PHP and Manila time; show me a mock of each message and let me approve it before you build it)

1. `messages.py`, every template in one place. The daily message at 3:00 PM: first the strong picks, each with the game and first pitch, bet type and side, reference odds and book, the lowest odds worth taking, the model’s, market’s and blended chances, edge, confidence (Low, Medium or High, from edge size and data completeness), stake in PHP and 2 or 3 plain reasons; then the price checks, each with the lowest odds worth taking and the `/odds` reply to send. Then the parlay, if any, marked as tracked separately. On a day with neither: “No strong picks today. Skipping is part of the plan.”
2. The other five message types. Updates: “Pick 2 changed: the Red Sox starter was scratched. New edge 1.1%, so it’s no longer a strong pick. If you haven’t bet, skip it.” Postponements: “Game postponed. Pick 1 is cancelled. If you already bet, check your book’s rules; most void the bet.” Morning results: yesterday’s picks, bankroll and streak. Weekly summary (Monday, after the results job): record, profit with its likely range, CLV of picks and leans, results against the baselines, best and worst picks, skipped against placed picks, and how many book prices I’ve logged toward the gate. Alerts: a source broke, a job didn’t run, odds credits are low, or a stop rule fired, with the self-review questions.
3. `commands.py`, answering only my chat ID and silently ignoring everyone else: `/today` (today’s picks and price checks with their latest status); `/odds <number> <odds>` (my book’s price: recompute edge and stake, log the price for the gate, and turn a price check into a strong pick if the edge reaches 3%); `/placed <pick> <odds> <stake>` (warn me if the odds are below the minimum); `/skip <pick> <reason>`; `/note <pick> <text>`; `/stats` (bankroll, record and CLV); and `/pause`, `/resume` and `/help`.
4. `src/betting/behaviour.py`, the overbetting warnings: a stake above the suggestion, more than 3 bets in a day, total stakes above the daily cap, betting while paused, and raising stakes right after a loss (chasing).
5. `listener.py`: `python manage.py bot` listens while the laptop is on. Explain how commands will work in the cloud in version 2 (Phase 9): each scheduled run reads new messages, which Telegram keeps for 24 hours, so replies may wait until the next run.
6. Launch check: paper mode on, with the start date (Opening Day) and length (8 weeks); the go-live gate scheduled for the end of the paper test; and the README finished, including a “when something breaks” page with the 10 likeliest problems and how to fix each.

Example daily message (a starting point, not final):

```
MLB for Thu 15 Apr (US date): 1 strong pick, 2 price checks
Bankroll 10,000 PHP. Paper test, week 4 of 8.

Strong pick
1) Under 8.5 runs, Padres at Giants
   Reference 2.01 (Pinnacle). Bet only at 1.94 or better.
   Model 58%, market 49%, blend 53%. Edge 3.4% at 1.95.
   Confidence: Medium. Stake 100 PHP.
   First pitch 9:45 AM Fri, Manila.
   Why: both starters struck out 28% of batters in their last 5 starts.
        Wind blowing in from center field lowers scoring.

Price checks (worth it only at these odds or better)
2) Mets moneyline vs Braves: 1.90. Reply /odds 2 <your price>
3) Over 9 runs, Reds vs Cubs: 1.97. Reply /odds 3 <your price>

After you bet, reply: /placed 1 1.96 100
```

**Outputs:** six message types on my phone, the commands above, book prices, bet logs and notes in the database, overbetting warnings, and a finished launch check.

**Tests:** templates render for 0, 1 and 3 picks, with and without price checks and a parlay; /odds turns a price check into a pick only when the edge reaches 3%; commands parse, and bad input gets a friendly help reply; messages from other chat IDs are ignored; each overbetting warning fires in a fake scenario; long messages are split under Telegram’s 4,096-character limit.

**Done when**

- [ ] I approved the format of every message type.
- [ ] A replayed day sends picks, price checks, an update, a cancellation and results to my phone, and every command works from it.
- [ ] The weekly summary looks right for a replayed week.
- [ ] Paper mode is on, with the start date and the gate’s date set, and the README is finished.
- [ ] **Partner check:** a message from another Telegram account gets no reply, and `/placed` and `/odds` write the right rows to the database.

### Phase 8: Dashboard (version 2)

*For you:* version 2. Until it’s built, Telegram’s `/stats` and the weekly summary do its job. Streamlit turns Python into a web page, so your partner can tweak the look later without learning web design.

**PHASE 8: DASHBOARD**

**Goal:** A private Streamlit dashboard that shows today’s picks, performance and risk at a glance, on my laptop and my phone.

**Inputs:** the two databases from Phases 1 to 7, mostly `data/live.db`: picks, price checks, leans, book prices, bets, results, bankroll, odds snapshots, model versions and job runs.

**Build** (in `src/dashboard/`: `app.py`, one file per page in `pages/`, `theme.py`, and `queries.py` with every database read in one place; the dark theme in `.streamlit/config.toml`)

1. Look: dark mode, clean and minimal like Notion (plenty of space, one simple font, thin borders, no clutter). Green for wins and profit, red for losses, and no other color unless it means something. PHP, decimal odds and Manila time everywhere. Columns stack on a phone. Footer: the data credits, active model version and last data update.
2. Main page. Top: today’s picks and price checks as cards (pick, odds, minimum odds, edge, stake, confidence, and status: new, changed or cancelled), plus the win rate (all time and last 30 days). Middle: the bankroll chart over time with the 25% stop line drawn on it; paper and real money shown separately, and the parlay on its own line. Side panel, like a trading screen: odds movement for today’s picks since 3 PM, confidence, the last 10 results as green and red dots, the current streak, the distance to the stop line (for example “1,240 PHP above the stop line”) and pause status.
3. Four more pages. Bet log: every pick and what I did (placed, skipped or extra), with filters, and a form that does exactly what the Telegram commands do. Performance: results by bet type, edge size and confidence; model against baselines; CLV over time for picks, leans and book prices; the go-live gate’s four bars as they stand; my gut against the model. Mistakes: losing picks with their “likely why” and my notes, plus the weekly reviews. Health: active model version, last retrain, reliability chart, data source status, odds credits left and recent job runs.
4. Privacy without a password. On the laptop: to open it on my phone, use the same home Wi-Fi only (never public Wi-Fi) or a free private-network app such as Tailscale; explain the safer simple option. In the cloud (Phase 9): a private Streamlit Community Cloud app that only my email can view, with sign-in by Google or an emailed link. Free accounts get one private app.

**Outputs:** `python manage.py dashboard` opens the main page and the four others.

**Tests:** each query returns the right numbers from a small fake database; the app and every page start without errors (Streamlit’s AppTest); the form writes exactly what the Telegram command writes.

**Done when**

- [ ] It looks clean in dark mode on my laptop and my phone.
- [ ] Today’s picks and win rate sit at the top, the bankroll chart shows the stop line, and the side panel shows odds movement, confidence, recent results and streaks.
- [ ] **Partner check:** the bankroll and win rate on screen match a direct database query.

### Phase 9: Learning loop and free cloud (version 2)

*For you:* version 2, and the biggest phase. Version 1 runs from your laptop, so this can wait until the paper test runs smoothly; until the cloud takes over, leave the laptop on overnight. Retraining stays off until the paper test ends, because the test must judge one frozen model.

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

### Phase 10: More data, bet types and player props (version 2)

*For you:* version 2, and optional. Build these pieces one at a time, during or after the paper test. None of them may touch the live model during the paper test, which must judge one frozen model, so each runs in shadow first. Player props come last, and only if your book offers them.

**PHASE 10: MORE DATA, BET TYPES AND PLAYER PROPS**

**Goal:** Add the version 2 pieces one at a time, each as a challenger that must pass the Brief’s success criteria before it changes a pick: richer data, more bet types and player props, then Kelly staking once the go-live gate has passed.

**Inputs:** the version 1 system and its logged predictions. pybaseball for Statcast only: its last release was September 2023 and its FanGraphs functions are blocked, so wrap it to allow switching to Baseball Savant’s own CSV download. MLB Stats API lineups and transactions (injured-list moves). Odds for new markets and props from The Odds API, fetched per game so they cost more credits, or prices I enter myself.

**Build, part 1: richer data** (in `src/data/` and `src/features/`)

1. `statcast.py` and `statcast_summary.py`: Statcast for 2015 to 2026 in small date chunks with pauses, saved as Parquet files by season in `data/raw/statcast/` (too big for SQLite) and resumable; then per-player, per-game tables (pitches, velocity, strikeouts, walks, whiffs, hard-hit balls and expected stats), each explained in the data dictionary. The first download takes a few hours, so I run it overnight in a second window.
2. `injuries.py`: injured-list stints (player, team, list type, start and end dates) from MLB Stats API transactions.
3. `lineups.py`: the 9 hitters’ strength against the starter’s throwing hand, with platoon splits shrunk toward league average, and how many regulars are missing. Lineups aren’t posted by 3 PM, so the 3 PM prediction uses a projected lineup, flagged as projected; the update job re-checks a pick when the real lineup posts.
4. `umpires.py`, optional: the plate umpire’s past called-strike tendency, only if the data is easy to get.
5. Add Statcast expected stats and velocity change to `pitchers.py`, rebuild the features, pass the leakage test, and compare the challenger with the live model on past seasons (success criteria 2 and 3).

**Build, part 2: more bet types** (only those my book offers)

1. Run line: the chance each team wins by 2 or more. F5: the same ideas on runs after 5 innings, including the chance of a tie (some books refund F5 bets on a tie). First inning: the chance at least one run scores. Add their labels to `build.py`, and backtest them where odds exist.
2. Add their odds to the 3 PM and closing calls only if the odds budget still holds; otherwise rely on price checks and the prices I enter.

**Build, part 3: player props** (in `src/features/props.py`, `src/model/props.py` and `src/betting/props_rules.py`)

1. Pitcher strikeouts: expected strikeouts = expected batters faced × strikeout chance per batter, then the chance of going over or under any line. Inputs: the pitcher’s strikeout rate, recent pitch counts and innings, the opposing lineup’s strikeout rate against his throwing hand, park and umpire.
2. Batter hits and total bases: expected plate appearances from the batting-order spot, the matchup against the starter’s hand, park and weather.
3. Same rules as before: no leakage, walk-forward testing, calibration, baselines (for example the player’s season average against the line), versioning and rollback. Fetch prop odds only for players where the model sees a possible edge. Props count toward the 3-picks-a-day limit (setting). If the player doesn’t play, or the pitcher doesn’t start, the pick is void.

**Build, part 4: going live with a challenger, and staking after the gate**

1. Shadow first: a challenger that passes its tests on past seasons runs next to the live model, logging its own 3 PM predictions and leans and sending nothing. It can replace the live model only after the paper test, and only if, over at least 8 weeks of shadow games, its log loss beats the live model’s and its leans pass bar (a) of the go-live gate.
2. Kelly mode in `stakes.py`, only after the gate passes: quarter Kelly on the blended chance and my book’s price, kept between 1% and 3% of the current bankroll.

**Outputs:** a report in `reports/` for each challenger against the live model; new bet types and props as shadow leans first, then as picks with their reasons in Telegram and on the dashboard; Kelly stakes after the gate.

**Tests:** the leakage test on every new feature; a projected lineup is flagged and never treated as posted; 25 batters faced at a 28% strikeout rate gives about 7 expected strikeouts; a scratched player makes the pick void; the odds budget still holds with new markets and props on; a challenger can’t replace the live model during the paper test; Kelly stakes stay between 1% and 3%.

**Done when**

- [ ] Each challenger has a report against the live model, and only winners went live, after their shadow weeks.
- [ ] Strikeout props are tested on past seasons for accuracy and calibration (prop odds history is rarely free), then run in shadow before any is sent as a pick.
- [ ] **Partner check:** the strikeout example matches a hand calculation (25 × 0.28 = 7), and the void rules match our book’s rules.

## Part C: Schedule

Week 0 starts Monday, Dec 21. The weeks below are targets, not deadlines: a phase takes as many sessions as it needs, and each Sunday you take 10 minutes to compare where you are with the list. The date that matters is Opening Day (scheduled for Mar 24–25, 2027). Version 1 (Phases 0 to 7) must be done by then, because it puts paper picks on your Telegram from your laptop; leave the laptop on overnight during the paper test so the update and closing jobs run. Version 2 (Phases 8 to 10) is optional and comes during or after the paper test, one challenger at a time. Two tripwires: if Phase 3 isn’t done by Feb 7, version 1 goes moneyline-only; if Phase 6 isn’t done by Mar 14, automate the closing job first and run the 3 PM job by hand for the first weeks of the paper test. After 8 weeks of paper picks, the strict go-live gate decides on real money.

*Chart: Version 1 by Mar 7, paper test from Opening Day, real money no sooner than May 20 (plan timeline · Dec 2026 to May 2027)*

The dashed line marks the scheduled Opening Day. If the lockout moves it, the paper test and the gate move with it.

**Week by week** (targets; tick a line when its Done list is complete)

- [ ] Week 0, Dec 21–27: Git, Claude Code, the repo, the exported master-prompt.md, a Telegram bot and an Odds API key ([How to use these prompts](#m93x0jb0bht.61638)).
- [ ] Week 1, Dec 28–Jan 3: Phase 0, setup.
- [ ] Week 2, Jan 4–10: Phase 1, game history.
- [ ] Week 3, Jan 11–17: Phase 2, weather, odds history and data health. On Dec 21 we chose to paper-test before buying the paid odds month, so Phase 2 uses the free 2025 odds only.
- [ ] Week 4, Jan 18–24: Phase 3, features.
- [ ] Week 5, Jan 25–31: Phase 4, the moneyline model and baselines.
- [ ] Week 6, Feb 1–7: Phase 5, the blend, betting rules, backtest and gate: the first real verdict, then the 2026 final exam.
- [ ] Weeks 7 and 8, Feb 8–21: Phase 6, daily pipeline.
- [ ] Week 9, Feb 22–28: Phase 7, Telegram bot and launch check.
- [ ] Week 10, Mar 1–7: the totals model (Phase 4, step 7), with its blend, backtest and 2026 exam.
- [ ] Buffer, Mar 8–23: finish leftovers and fix bugs. Replays here only check the software; nothing counts toward the paper test.
- [ ] Opening Day, Mar 24–25: the 8-week paper test starts with the first real regular-season games. Version 1 must be done by then.
- [ ] During the paper test, if you want them: version 2 pieces (Phases 8 to 10), none of which may change the frozen model.
- [ ] During the paper test, once it shows promise (the shadow leans' CLV above zero after about 4 weeks): decide whether to buy the paid odds month (about $30) to test the blend and the backtest on 2021–2024 and 2026 too. It adds evidence for the gate and next season's blend; it can't change the frozen model.
- [ ] Around May 19: the paper test ends; run the strict go-live gate, then the stop-and-rethink list or the checklist below.

**If the lockout moves Opening Day.** MLB owners locked out the players on Dec 2, 2026, and talks were set to resume after New Year’s ([CBS Sports](https://www.cbssports.com/mlb/news/mlb-cba-negotiations-timeline-2026/)). Opening Day is scheduled for Mar 24 (one game) and Mar 25 (full slate) ([2027 season](https://en.wikipedia.org/wiki/2027_Major_League_Baseball_season)). If it slips, use the extra time to finish the build, then wait: the paper test starts with the first real regular-season game, with no spring-training or past-game stand-ins, and the gate moves back by the same amount. After the 2022 lockout the season opened Apr 7 after a short spring training, so expect starting pitchers to go shorter in the first weeks.

**If the gate says NOT YET: stop and rethink**

Don’t extend the test or lower a bar (success criterion 7). Work down this list, then start a fresh 8-week paper test with the changed model and the same strict bars.

- [ ] Read the gate report and note which bars failed, with their numbers and ranges.
- [ ] Bar (a) failed: the model isn’t beating the market’s 3 PM prices. Break lean CLV down by market, month and edge size to see where it fails, then rethink the features for that part, try version 2 data (Statcast, lineups) as challengers, or drop a market that shows nothing.
- [ ] Bar (a) passed but (b) failed: if you logged fewer than 100 prices, log every price check next time; otherwise your book’s prices eat the edge, so compare Betano’s and OKBet’s prices with ArenaPlus’s on the same games before changing the model.
- [ ] Bar (c) or (d) failed: fix the calibration, the bugs or the jobs first; the CLV numbers can’t be trusted until they pass.
- [ ] Compare the paper test with the backtest and the 2026 final exam. If the paper test is much worse, look for leakage before anything else.
- [ ] Write what you’ll change, and why, in `docs/decisions.md` before the fresh test starts.
- [ ] If a second fresh test also says NOT YET, keep PS5 on paper. Never going live beats betting without proof.

**Before you bet real money**

- [ ] The go-live gate says PASS on all four strict bars, and you agree after reading its reasons.
- [ ] Your account at a PAGCOR-licensed book is verified in your own name, and you’ve read its terms on who may play. PAGCOR’s charter bars students of any school, college or university from casino play, and PAGCOR has voided online winnings of barred bettors ([GMA News](https://www.gmanetwork.com/news/topstories/nation/955922/pagcor-p129-million-online-gambling-prizes-banned-bettors-voided/story)), so check how your book’s terms treat that.
- [ ] The bankroll is money you can lose without missing food, rent or tuition.
- [ ] You set a deposit limit in your book account, if it offers one.
- [ ] You know PAGCOR’s self-exclusion route (its National Database of Restricted Persons) if betting stops being fun ([Focus Gaming News](https://focusgn.com/asia-pacific/pagcor-consolidates-player-exclusion-rules-and-sets-24-hour-refund-requirement)).

## Plain-language glossary

Every betting, modeling and tool word in this doc, grouped by topic: bets, odds, money, testing, the model, then the coding tools.

| Term | Plain meaning |
| --- | --- |
| Moneyline | A bet on which team wins the game. |
| Run line | A moneyline with a 1.5-run handicap: the favorite must win by 2 or more, and the underdog covers if it wins or loses by 1. |
| Total (over/under) | A bet on whether both teams’ combined runs go over or under a number, such as 8.5. |
| F5 (first five innings) | A bet settled on the score after 5 innings, so it’s mostly about the two starting pitchers. |
| YRFI / NRFI | “Yes/No run first inning”: whether at least one run scores in the 1st inning. |
| Player prop | A bet on one player, such as a pitcher’s strikeouts. |
| Parlay | Several bets joined into one; every leg must win. It pays more and loses more often. |
| Decimal odds | Total return for each 1 peso staked. At 1.95, a 100 PHP bet returns 195 PHP (95 profit). |
| Implied probability | The chance the odds suggest: 1 ÷ decimal odds. Odds of 1.95 imply 51.3%. |
| Vig (margin) | The bookmaker’s built-in cut. It’s why both sides’ implied chances add up to more than 100%. |
| Fair (no-vig) probability | The market’s chance once the vig is removed. |
| Reference price | The odds The Odds API shows for a game, usually Pinnacle’s. Until you type in your book’s price, edges use it made 3% worse. |
| Blended chance | The model’s chance combined with the market’s no-vig chance at 3 PM, with weights learned from past seasons. Every edge is worked out from it. |
| Edge | What a bet is worth on average: blended chance × odds − 1. A 3% edge means about +3 PHP per 100 PHP staked over many bets. |
| Minimum odds | The lowest odds still worth betting: (1 + 3%) ÷ blended chance. At a 53% blended chance, that’s 1.94. |
| Strong pick | A bet with an edge of at least 3% at the price you can get. At most 3 a day. |
| Price check | A lean that isn’t a strong pick at the reference price but might be at your book’s. Send your book’s price with /odds, and it becomes a strong pick if the edge reaches 3%. |
| Kelly, fractional Kelly | A formula that sizes bets by edge. After the gate passes, version 2 uses a quarter of it, kept between 1% and 3% of the bankroll; until then, every stake is 1%. |
| Bankroll | The money set aside only for betting. |
| Drawdown | How far the bankroll has fallen from its starting amount. |
| Paper test | Tracking picks as if betting, with no real money. Ours lasts 8 weeks from Opening Day. |
| Shadow lean | For every game and market, the side where the model’s chance is at least 1 point above the market’s no-vig chance. Leans are logged, never sent, and their CLV is the gate’s main test. |
| Backtest | Replaying past seasons to see how the rules would have done. |
| Final exam (2026) | The 2026 season, kept unseen while we build and run once at the end of Phase 5, so the model is judged on games it never saw. |
| CLV (closing line value) | Whether you got a better price than the final one before first pitch. For a lean, how far the market’s no-vig chance moved toward it between 3 PM and the close; at your book’s price, that price × the closing no-vig chance − 1. Beating the close regularly is the best early sign of a real edge. |
| Go-live gate | The strict check at the end of the paper test. All four bars (CLV of leans, CLV at your book’s prices, calibration and reliability) must pass before real money may start. |
| Challenger | A new model or data piece tested against the live model. It replaces the live model only if it wins under the Brief’s rules, and never during the paper test. |
| Calibration | Whether “60%” predictions really win about 60% of the time. |
| Log loss, Brier score | Scores for how good the probabilities are; lower is better. |
| Leakage | When a model accidentally uses future information. It looks great in testing and fails live. |
| Prediction moment | 07:00 UTC on the game’s US date, which is 3 PM in Manila. Every prediction, past or live, uses only what was known then. |
| Walk-forward testing | Train on the past, test on the next season, then move forward. The future never mixes into training. |
| Feature | One input number the model learns from, such as a pitcher’s strikeout rate. |
| Label | The answer the model learns to predict, such as who won. |
| Shrinkage | Pulling a number based on few games toward last season or the league average, so 2 starts don’t count like 30. |
| LightGBM | The machine-learning library we use. It builds many small decision trees and adds them up. |
| Logistic regression | A simple model that weighs a few inputs and turns the total into a chance. It is the challenger LightGBM must beat, and it also does the blend. |
| Elo | A team rating that rises after a win and falls after a loss, more when the result was a surprise. With a starting-pitcher adjustment, it is the main baseline to beat. |
| Negative binomial | A way to turn expected runs into the chance of every score, allowing for blowouts. It gives the over and under chances for any total line. |
| SHAP values | A way to see which inputs pushed a prediction up or down; used to write each pick’s reasons. |
| Statcast | MLB’s tracking data: pitch speed, spin, how hard balls are hit, and more. Used from version 2. |
| Probable pitcher | The starter a team has announced for an upcoming game. |
| Pythagorean win rate | A team’s expected win rate from runs scored and runs allowed. |
| Lockout | A work stoppage started by team owners during contract talks with players. |
| Repository (repo) | The project’s folder on GitHub, with the full history of every file. |
| Commit, push, pull | A commit saves a snapshot of your changes with a short note; a push uploads your commits to GitHub; a pull downloads the newest ones, such as your partner’s. |
| Virtual environment | A private set of Python packages for this project, so it can’t clash with anything else on the laptop. |
| AGENTS.md, CLAUDE.md | Instruction files that coding assistants read at the start of every session. Ours hold the Project Brief. |
| Plan mode | A Claude Code mode (Shift+Tab) where Claude reads and plans but changes nothing until you approve. |
| Skill (Claude Code) | A saved instruction file in `.claude/skills/` that becomes a shortcut. Ours are `/phase N`, to start a phase, and `/wrap-up`, to end a session. |

## Data sources and terms to respect

Every source here was checked on Dec 20 and 21, 2026. Terms and free limits change, so the AI re-checks them in Phases 1 and 2.

| Source | Used for | Terms in short |
| --- | --- | --- |
| [Retrosheet](https://www.retrosheet.org/game.htm) | Game history 2015–2026; the 2026 season was published Dec 14, 2026 ([SABR](https://sabr.org/latest/retrosheet-announces-fall-2026-updates/)) | Free. Show this notice: “The information used here was obtained free of charge from and is copyrighted by Retrosheet. Interested parties may contact Retrosheet at www.retrosheet.org.” |
| MLB Stats API ([Python wrapper](https://github.com/toddrob99/MLB-StatsAPI)) | Schedule, probable pitchers, game status and this season’s box scores; lineups and injured-list moves in version 2 | MLB’s [notice](http://gdx.mlb.com/components/copyright.txt) allows only individual, non-commercial, non-bulk use. Cache and go slowly. |
| [pybaseball](https://github.com/jldbc/pybaseball) (Baseball Savant) | Statcast pitch data, in version 2 | Last release Sept 2023, and its FanGraphs functions are blocked ([report](https://zenn.dev/shogaku/articles/pybaseball-oss-contribution-report?locale=en)). Use it for Statcast only. |
| [Chadwick Bureau register](https://github.com/chadwickbureau/register) | Linking player IDs across sources | Open Data Commons Attribution License; credit the Chadwick Bureau. |
| [Open-Meteo](https://open-meteo.com/en/terms) | Day-ahead forecasts for totals: past ones from the Previous Runs API (mostly from January 2024) and live ones from the Forecast API | Free for non-commercial use under 10,000 calls a day; CC BY 4.0 credit. |
| [The Odds API](https://the-odds-api.com/) | 3 PM and closing odds on the free plan; past odds from one paid month | Free plan: 500 credits a month, no historical odds. A call costs markets × regions; up to 10 named books count as one region, and a call that finds no games is free ([docs](https://the-odds-api.com/liveapi/guides/v4/), [markets](https://the-odds-api.com/sports-odds-data/betting-markets.html)). The 20K plan ($30 a month) adds past snapshots from June 30, 2020, at 10 credits per market per region. Pinnacle is in the EU region. |
| Historical odds files | The blend and backtests | Only data whose license or terms allow personal use: a free 2025 MLB odds set with opening and closing prices, under CC BY 4.0 ([Hugging Face](https://huggingface.co/datasets/minmaxxxer/mlb-closing-odds-2025)), plus the paid month’s 07:00 UTC snapshots for 2021–2024 and 2026, if The Odds API’s terms let us keep them (Phase 2 checks). |
| [Telegram Bot API](https://core.telegram.org/bots/api) | Picks, alerts and commands | Free. Unread messages wait up to 24 hours, so cloud jobs can pick up your commands. |
| [GitHub Actions](https://docs.github.com/en/billing/concepts/product-billing/github-actions) | Free cloud scheduler, in version 2 | Free accounts get $12 of compute a month for private repos, about 2,000 Linux minutes. |
| [Streamlit Community Cloud](https://docs.streamlit.io/deploy/streamlit-community-cloud/share-your-app) | Hosting the dashboard, in version 2 | One private app per account; viewers sign in with Google or an emailed link. |

**Schedule and rules:** [2027 MLB season](https://en.wikipedia.org/wiki/2027_Major_League_Baseball_season) · [lockout timeline (CBS Sports)](https://www.cbssports.com/mlb/news/mlb-cba-negotiations-timeline-2026/) · [ball-strike challenge system from 2026 (MLB)](https://www.mlb.com/press-release/press-release-mlb-announces-abs-challenge-system-coming-to-the-major-leagues-beginning-in-the-2026-season) · [PAGCOR barred bettors (GMA News)](https://www.gmanetwork.com/news/topstories/nation/955922/pagcor-p129-million-online-gambling-prizes-banned-bettors-voided/story) · [PAGCOR exclusion rules (Focus Gaming News)](https://focusgn.com/asia-pacific/pagcor-consolidates-player-exclusion-rules-and-sets-24-hour-refund-requirement)

**Tools:** [Claude Code setup](https://code.claude.com/docs/en/setup) · [CLAUDE.md and AGENTS.md](https://code.claude.com/docs/en/memory) · [plan mode](https://code.claude.com/docs/en/permission-modes) · [skills, for /phase and /wrap-up](https://code.claude.com/docs/en/skills) · [blocking files with deny rules](https://code.claude.com/docs/en/permissions) · [Antigravity rules and AGENTS.md](https://antigravity.google/docs/rules)
