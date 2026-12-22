# Project PS5

Project PS5 is our personal MLB picks assistant. Each day at 3 PM Manila it will look at the day's games, compare a machine-learning model with the betting market, and send at most 3 strong picks to my Telegram. It only suggests: it never places bets, logs in to betting sites or moves money. It runs on paper (no real money) until the go-live gate passes.

- The rules for the whole project are in [AGENTS.md](AGENTS.md), the Project Brief.
- Where the build stands is in [PROGRESS.md](PROGRESS.md), and the work diary is [LOG.md](LOG.md).
- Each phase's instructions are in [phases/](phases/), and the full plan is [docs/master-prompt.md](docs/master-prompt.md).

**Status:** Phases 0 to 6 are built: setup, game history, weather and odds history, features, the model, the blend and backtest, and the daily jobs. Next is Phase 7, the Telegram messages and commands. The laptop still needs its own backfill and each phase's Partner checks (see Done when in [PROGRESS.md](PROGRESS.md)).

---

## Beginner guide (Windows)

**The easy way: the menu.** Once the one-time setup below is done, double-click `PS5.bat` in the `mlb-picks` folder. A window opens with a numbered list: type a number and press Enter. It covers the everyday things: today's picks, the paper test's stats, the checks, a job by hand when one didn't run, the Telegram bot, setting up the automatic jobs and getting the latest version. Each choice runs the same command you could type, then comes back to the list. To put the menu on your desktop: right-click `PS5.bat`, choose "Show more options", then "Send to" and "Desktop (create shortcut)". The same menu also opens with `python manage.py menu`.

For the setup itself, and for anything the menu doesn't have, you type the commands below in PowerShell, inside the `mlb-picks` folder. Each block is one command per line.

### 1. One-time setup

**Python 3.12.** Check whether you have it:

```powershell
py list
```

If `py` isn't recognized, install the Python install manager first:

```powershell
winget install 9NQ7512CXL7T
```

If winget asks you to agree to the Store's terms, type Y. (You can also get it from the Microsoft Store: search for "Python Install Manager".) Then close and reopen PowerShell.

If 3.12 isn't in what `py list` shows, install it:

```powershell
py install 3.12
```

If it offers to add a folder to your PATH, either answer is fine; we only use `py` and `python`.

**The code.** If you haven't yet:

```powershell
git clone https://github.com/myyojgoroxastabuno-ai/mlb-picks
cd mlb-picks
```

**The project's own Python and packages.** This makes a private Python in a `.venv` folder (a "virtual environment") and installs the exact package versions in `requirements.txt`:

```powershell
py -V:3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

You never need to "activate" it: `python manage.py ...` switches to `.venv` by itself. After a `git pull` that changed `requirements.txt`, run the second line again (the doctor tells you when).

### 2. Your secrets (bot token, chat ID, Odds API key)

Secrets live in `config/secrets.toml`. Git ignores that file, so it never reaches GitHub, and Claude Code's settings block Claude from opening it. Make your copy from the safe template and open it in VS Code:

```powershell
Copy-Item config\secrets.example.toml config\secrets.toml
code config\secrets.toml
```

(No VS Code? `notepad config\secrets.toml` works too.)

Replace each `PASTE-...` value, keeping the double quotes:

1. **bot_token**: the token @BotFather gave you, like `"123456789:AAE..."`.
2. **chat_id**: your own chat with the bot. To find it, open your bot in Telegram and press **Start** (or send it "hi"), save the file with the token filled in, then run:

   ```powershell
   python manage.py chat-id
   ```

   It lists the chats that messaged the bot. Copy the number next to your name (the `private` one) into `chat_id`.
3. **key** under `[odds_api]`: your key from the-odds-api.com.

Save the file. Never paste these values into Claude, Antigravity or a chat; type them into the file yourself. Your partner makes their own `secrets.toml` the same way, with the values you share privately.

### 3. Check everything with the doctor

```powershell
python manage.py doctor
```

It prints one line per part. Green **OK** means fine, red **FAIL** means fix it (the fix is printed under the line), and yellow **WARN** is worth a look but doesn't block anything. It never shows a secret's value, and it never sends a message.

| Line | What it checks | Usual fix when it's red |
|---|---|---|
| Python | Python 3.12, running from `.venv` | `py install 3.12`, then make `.venv` again (step 1) |
| Packages | every package in `requirements.txt`, at the pinned version | `.venv\Scripts\python -m pip install -r requirements.txt` |
| Settings | `config/settings.toml` loads and its money rules make sense | the message names the setting; `git checkout config/settings.toml` restores the original |
| Secrets | each secret is present (values stay hidden) | step 2 above |
| History DB, Live DB | `data/mlb.db` and `data/live.db` open, with the right tables | close any program using `data/`; never delete the files |
| Telegram | the token works and the bot can reach your chat | press Start in your bot; check the token and `chat-id` |

When every line is green, you're set up.

### 4. Say hello

```powershell
python manage.py hello
```

"Hello from Project PS5" should arrive on your phone within seconds.

### 5. Run the tests

```powershell
python manage.py test
```

The tests never use the internet or your real secrets: Telegram is replaced by a fake. Add `-k` and a word to run only some, for example `python manage.py test -k config`.

### 6. Building with Claude Code: the shortcuts

| Type this in Claude Code | What happens |
|---|---|
| `/phase 1` | Starts Phase 1: Claude pulls, puts your name on the "Working now" line, copies the phase's steps into `PROGRESS.md`, shows a plan and waits for your go. |
| `Read PROGRESS.md and continue` | Picks up at the first unticked step, on either laptop. |
| `/wrap-up` | Before you stop: Claude notes where it stopped, adds a `LOG.md` entry, clears "Working now", commits and pushes. |

Start a phase in plan mode (press Shift+Tab until it says "plan mode on"). The full how-to, with the usage tips, is at the top of [docs/master-prompt.md](docs/master-prompt.md).

### 7. Load the game history (Phase 1)

```powershell
python manage.py backfill
```

This fills `data/mlb.db` with every MLB game from 2015 to 2026: scores, runs by inning, starting pitchers, lineups, every player's batting and pitching line, and the ballparks. The first run downloads about 40 files, roughly 250 MB (Retrosheet's 12 season files, the Chadwick register's 16 player files, MLB's schedules and ballparks), so give it 5 to 30 minutes, depending on the connection, and keep about 500 MB free (the finished `data/mlb.db` is about 170 MB). Downloads are kept in `data/raw/`, so nothing downloads twice. A test run in the cloud on Dec 21, 2026 loaded all 28,102 games, and every season said OK.

- If it stops (the Wi-Fi drops, the laptop sleeps, you press Ctrl+C), run the same command again. It carries on from where it stopped, and a second run never adds duplicates.
- At the end it writes a data report, `reports/data_report_<date>.md`. Open it: the table should show about 2,430 regular-season games for each season (898 for 2020), and every season should say OK. A season one or two games short names the teams that played 161 (a rained-out game never made up) or 163 (a tiebreaker). Anything listed as a problem needs a look before Phase 2.
- `python manage.py backfill --from 2024 --to 2024` loads one season. `--redo` downloads and loads the chosen seasons again, for when Retrosheet publishes corrections.
- `python manage.py game NYA202404010` shows one stored game (score, runs by inning, starters, lineups) with its mlb.com link, to compare by eye.

### 8. Weather, odds history and health checks (Phase 2)

```powershell
python manage.py backfill-extra
python manage.py health
```

`backfill-extra` adds two things on top of the game history (run `backfill` first):

- the **day-ahead weather** for every game from 2024 on: Open-Meteo's forecast made 24 hours before first pitch (temperature, humidity, wind and how much of it blows out to center field, and the rain forecast). One download per ballpark per season, about 25 MB in all; the cloud test run took about 8 minutes, because Open-Meteo answers slowly for a whole season;
- the **free 2025 odds set**: the market's opening and closing prices for every 2025 game, linked to our games.

Like the backfill, it carries on after a stop and writes a report, `reports/extra_report_<date>.md`, with the weather and odds coverage by season. Seasons other than 2025 show "paid month not bought": we chose to paper-test before paying for The Odds API's past odds (see `docs/decisions.md`).

`health` checks every data source (MLB, the weather forecast, The Odds API, the stored history, the live database and Telegram) and prints one line each. A broken source sends you a Telegram alert that says what broke, what it means and what to do, and turns off the picks that need it until a later check finds it working; then a second message says it's fixed. A warning, like The Odds API's credits running low, alerts without turning picks off. `python manage.py health --test-alert` sends a practice alert, so you can see alerts reach your phone.

`python manage.py odds-check` is optional: it asks The Odds API which games it listed at 3 PM Manila on 5 past dates (1 credit each) and saves `reports/odds_check_<date>.md`. Run it before ever buying the paid month, and show Claude the result.

### 9. Features: what the model learns from (Phase 3)

```powershell
python manage.py build-features
python manage.py build-features --date 2026-07-04
```

The first command turns the history into one row of numbers per game, the **features**: each starter's recent strikeout, walk and home-run rates, the bullpens' form and tiredness, each team's hitting against the opposing starter's hand, Elo ratings and recent results, the park and the weather, and the kind of game. It takes about 20 seconds and fills the `features` table in `data/mlb.db`. Run it again after every `backfill` or `backfill-extra`.

The big rule: each game's numbers use **only games finished on earlier US dates**, as they stood at 3 PM Manila that day. The model never peeks at the future.

- `--date 2026-07-04` shows that day's games with their key numbers as a table, using only what was known that day.
- `--game NYA202607040` shows every number of one game, and each starter's last 5 starts with the rates worked out by hand.
- `--check-leakage 20` picks 20 random games and rebuilds each from only what was known at the time; every one must match the stored row exactly. It takes about a minute.

### 10. The model and its report (Phase 4)

```powershell
python manage.py train
python manage.py models
python manage.py predict --date 2025-07-04
```

`train` takes about 2 minutes. It tests two models the honest way: each season from 2019 to 2025 is predicted by models trained only on the seasons before it (**walk-forward testing**), then compared with simple baselines like Elo and with the market where we have odds. It keeps LightGBM only if it beats the logistic regression, trains the winner through 2025, saves it in `models/` and writes `reports/model_report_<version>.md`. Open that report: it says in plain words which model won and whether it met success criterion 2, with tables by season, month and team, and charts of predicted chances against what happened. 2026 is never read here: it's the final exam, run once in Phase 5.

- `models` lists every saved model and which one is live. `promote <version>` makes one live (refused while the paper test runs), and `rollback` brings back the one before.
- `predict --date 2025-07-04` shows that day's chances from the live model (or the newest one, before any is live), with 2 or 3 reasons for each pick.

### 11. The blend, the backtest, the gate and the final exam (Phase 5)

```powershell
python manage.py blend
python manage.py backtest
python manage.py gate
```

Each takes under a minute and writes a report in `reports/`.

- `blend` mixes the market's chance with the model's (**the blend**) and asks whether the model adds anything the market doesn't already know (success criterion 3). It writes `reports/blend_<version>.md`. `python manage.py blend --save` writes the fitted weights into `[blend]` in `config/settings.toml`, but only between seasons, never during the paper test, and only if the rules in `docs/decisions.md` allow it. Until then the blend is market-only, so no pick can be strong.
- `backtest` replays every development season that has odds, day by day, with all the money rules: which picks it would have sent, the stakes, the results, the bankroll and the stop rules. It writes `reports/backtest_<date>.md` with plain-words results, a likely range for the profit (the **luck check**), the closing-line value (**CLV**: did the price move our way after we bet?), a bankroll chart per season and every bet in a CSV. Until the paid month only 2025 has odds.
- `gate` is the go-live gate from success criterion 4. It prints PASS or NOT YET with every bar. Before the paper test starts it rehearses on the backtest, so it says NOT YET by design. Once `paper_test.start_date` is set and that day has come, it judges the paper test's own data in `live.db` (so far, until the 8 weeks are over).
- `python manage.py train --final` is the one-time 2026 final exam. Its model part ran on Dec 22 (`reports/final_exam_ml-20261221-1.md`), so running it now only says so. When the paid month brings 2026's odds, the same command runs the market part (the blend and backtest on 2026) once. Never run it on a second model: it refuses.

### 12. The daily jobs and Task Scheduler (Phase 6)

Four jobs run each day. Try them on a past day first. With `--date`, a job replays that day using only what was known then. It saves into `data/replay.db`, never into the paper test's `live.db`, and it uses no odds credits.

```powershell
python manage.py daily --date 2025-07-01
python manage.py closing --date 2025-07-01
python manage.py update --date 2025-07-01
python manage.py results --date 2025-07-01
```

Each job's report gives times in Manila. They are listed here in the order a day happens:

- `daily`, at 3:00 PM:
  - It reads today's games and probable starters, the weather forecast, the 3 PM odds and the model's chances, then blends the model with the market.
  - It makes the strong picks, the price checks, the parlay and the shadow leans.
  - It saves each pick with a snapshot of the numbers behind it. Running it twice changes nothing.
  - It sends the 3 PM message to your Telegram: the strong picks, then the price checks with the `/odds` reply to send, then the parlay. A day without strong picks says "Skipping is part of the plan." A paused or blocked day says why there are no picks, and a day without games sends nothing. Each message goes out once. If Telegram can't be reached, the next job sends it with a "Sent late" line on top, for up to 12 hours.
  - A replay (`--date`) shows the message in its report but sends it only with `--send`, marked "REPLAY of a past day, not real picks.", so a rehearsal never looks like a real pick.
- `update`, every hour from 9:00 PM to 10:00 AM: checks the picks again when a starting pitcher changes, a game is postponed or a start time moves. It marks each pick "still good", "changed" or "cancelled", and sends one Telegram update for what changed: a new starter and the new edge, a moved first pitch, or a postponed, cancelled or suspended game (with MLB's reason, like rain).
- `closing`, every 15 minutes from 10:30 PM to 10:30 AM: takes the closing odds 5 minutes before each wave of games, at most 4 waves a day. CLV is measured against these prices.
- `results`, at 2:00 PM the next day:
  - It grades the picks: win, loss, push or void.
  - It adds the closing-line value (CLV).
  - It saves yesterday's box scores into the history.
  - It updates the bankroll and checks the stop rules.
  - It sends the results message: each strong pick with its result and CLV, your own bets, the parlay, the day, the bankroll, the losing streak and the leans' CLV. If a stop rule fired, a ⛔ alert follows: after 5 losses in a row it has the self-review questions, and picks restart with `/resume reviewed`; after the 25% drop, only `/resume restart` restarts them.
  - After Sunday's games (Monday 2 PM in Manila), it also sends the weekly summary: the record, profit and CLV with their likely ranges, the shadow leans, what every home team and every favorite would have done, and the best and worst CLV. `python manage.py weekly` shows it again.
- Alerts: a broken source, a missed 3 PM run, The Odds API's credits running low (counting our own monthly budget), a job that stops with an error, and the stop rules. Each says what broke, what it means and what to do, and goes out once. If Telegram can't be reached, the next job tries again, like any message.
- `odds N PRICE` logs your book's price for pick or price check N, like `python manage.py odds 3 1.95`. The edge is worked out again at that price. A price check that reaches 3% becomes a strong pick, and a pick that falls below 3% is dropped. Phase 7 adds `/odds` in Telegram for the same thing.
- `placed N PRICE STAKE` logs a bet you placed, like `python manage.py placed 1 3.10 100`. It warns you if the price is below the lowest odds worth taking, or if you bet more, or more often, than the plan suggests (a bigger stake, a 4th bet in a day, stakes over the daily cap, a bet while picks are paused, or a bigger stake right after a loss). `skip N REASON` logs a pick you didn't bet, and `note N TEXT` saves a note. Phase 7 adds `/placed`, `/skip` and `/note` in Telegram for the same things.

Without `--date`, a job works on today and writes into `live.db`. `daily` and `closing` spend The Odds API's credits, about 10 a day, and the budget keeps them under 400 a month.

**Let Windows run the jobs.** Do this once, on the laptop:

```powershell
python manage.py tasks
```

It writes five Task Scheduler files into `data\tasks\` and prints five `schtasks` lines: the four jobs, and the bot that answers your Telegram commands (step 13). Paste those lines into PowerShell to add them to Windows, or run `python manage.py tasks --add` (the menu's "Set up the automatic jobs") to add them in one go. It also prints the power settings that let the laptop wake up for the jobs.

- On game nights, keep the laptop plugged in and stay signed in. Locking the screen is fine.
- Two jobs never run at once: one waits for the other to finish.
- If `daily` hasn't run by 3:30 PM, the next job sends a missed-run alert to Telegram. If a job stops with an error, it sends an alert at once.
- No window pops up when a job runs. Each job's report goes into `logs\<Manila date>.log`.
- The bot entry is started every 5 minutes. While the bot runs, those starts do nothing, so a bot that stopped (a crash, a restart of Windows) is back within 5 minutes.

### 13. Telegram: messages and commands (Phase 7)

The bot sends you, in English, with decimal odds, PHP and Manila times:

- 3:00 PM: the strong picks, then the price checks, then the parlay, or "no strong picks".
- At night: an update when a starter changes, a first pitch moves or a game is postponed.
- 2:00 PM: the results. On Mondays, the weekly summary too.
- ⚠️ alerts when something breaks, and ⛔ when a stop rule pauses picks.

You can send it these commands. The numbers are the ones in the latest 3 PM message.

| Command | What it does |
|---|---|
| `/today` | The latest 3 PM message's picks and price checks, with their status now. |
| `/odds 4 2.15` | Your book's price for number 4. The edge is worked out again: a price check that reaches 3% becomes a strong pick, and a pick below 3% is dropped. Every price counts toward the 100 the go-live gate needs. |
| `/placed 1 3.10 100` | You bet number 1 at 3.10 for 100 PHP. It warns you if the price is below the lowest odds worth taking, or if you bet more, or more often, than the plan suggests. |
| `/skip 1 price too low` | You didn't bet number 1, and why. |
| `/note 1 any text` | A note on number 1. |
| `/stats` | The bankroll, the record, CLV and the go-live gate so far. |
| `/pause reason` and `/resume` | Stop picks for a while (shadow leans are still logged), and start them again. |
| `/resume reviewed`, `/resume restart` | After a stop rule fired: its alert says which one to send. |
| `/help` | The list. |

- The bot answers only your own chat (the `chat_id` in your secrets). Anyone else gets no reply at all.
- It answers while the laptop is on and signed in: Task Scheduler keeps `python manage.py bot` running (step 12). A reply comes within a few seconds.
- If the laptop was off, Telegram keeps your messages for 24 hours. The bot answers them when it's back, with a line saying when you sent each one, and a command counts as made when you sent it.
- Run the bot on one laptop only. A second copy (say, on your partner's laptop) makes one of them stop.
- To watch it work, run `python manage.py bot` in PowerShell; Ctrl+C stops it. If the scheduled one is already running, it says so and does nothing.
- To try a command on the laptop without Telegram: `python manage.py ask /today`. Add `--date 2025-07-02` to rehearse on a replayed day; its replies start with "REPLAY", and it writes only `data/replay.db`.
- A command that writes waits up to 2 minutes for a running job. If the job takes longer, it says so and changes nothing: send it again a little later.

### 14. Before Opening Day: the launch check (Phase 7)

The paper test starts on Opening Day, Wed 24 Mar 2027 (US date; MLB's first game is Red Sox at Mariners, at 8:10 AM Thu 25 Mar in Manila), and runs 8 weeks, to Tue 18 May. Its 3 PM message comes at 3 PM Manila on the same date. No real money is involved.

```powershell
python manage.py launch-check
```

It shows one line for each thing the paper test needs: paper mode, the dates, MLB's own Opening Day (asked fresh each time), the live model, the blend and the Task Scheduler entries. Red lines say how to fix them. Run `python manage.py doctor` too.

- **The lockout:** MLB's owners locked the players out on Dec 2, 2026. If the 2027 season starts late, the launch check says so. Then set `paper_test.start_date` in `config/settings.toml` to the new first day, before that day comes.
- **The model must be live before the start:** `python manage.py promote <version>`. Once the paper test starts, the model and the blend can't change until it ends.
- **The go-live gate's verdict** comes by itself: the 2 PM results after the last day (Wed 19 May) end with a 🏁 message, PASS or NOT YET, and the full report in `reports/gate_<date>.md`. Real money only if it says PASS and you agree.
- **On time** (go-live bar 4d) means the day's picks or "no picks" reached your Telegram by 3:30 PM, not just that they were made.
- **When something breaks** during the paper test: [docs/when-something-breaks.md](docs/when-something-breaks.md) has the 10 likeliest problems and how to fix each.

### If something goes wrong

During the paper test, start with [docs/when-something-breaks.md](docs/when-something-breaks.md). This table covers setup and the earlier phases' commands.

| What you see | What to do |
|---|---|
| `py` or `python` "is not recognized" | Install the Python install manager (step 1), then close and reopen PowerShell. |
| `py list` says it "can't open file" | An older Python launcher is in the way. Click Start, open Installed apps, search for "Python launcher" and uninstall it, then reopen PowerShell and try again. |
| The doctor says Python 3.13 or another version | `py install 3.12`, then `Remove-Item -Recurse -Force .venv` and make `.venv` again (step 1). |
| "A package is missing" | `.venv\Scripts\python -m pip install -r requirements.txt` |
| "The secret ... is missing" | The message names the secret and where it goes; see step 2. |
| "Telegram can't find your chat" | Open your bot in Telegram, press Start, and check `chat_id` with `python manage.py chat-id`. |
| "Couldn't reach Telegram" | Check the internet connection; some school or office Wi-Fi blocks Telegram. |
| The bot doesn't answer your commands | Is the laptop on and signed in? Run `python manage.py bot` in PowerShell: it says if the bot is already running, or shows what goes wrong. If you haven't yet, add the bot to Task Scheduler (`python manage.py tasks`). |
| The log says "Another program is reading this bot's messages" | The bot is running somewhere else too, like your partner's laptop. Stop it there: only one laptop runs the bot. |
| The doctor warns about OneDrive | Move the `mlb-picks` folder outside OneDrive, for example to `C:\Users\<you>\mlb-picks`. Syncing can damage database files. |
| The backfill says it "couldn't reach" a site, or "parts couldn't finish" | Check the internet connection and run the same command again; it carries on from where it stopped. |
| The backfill says Retrosheet uses a team code `teams.csv` doesn't list | Ask Claude to add the row to `data/static/teams.csv`, then run the backfill again. |
| The backfill says a Retrosheet "game type" or column is new | Retrosheet changed its files. Copy the message into Claude and ask it to update `src/data/retrosheet.py`. |
| `backfill-extra` says "No 2024 games are stored yet" | Run `python manage.py backfill` first, then `backfill-extra` again. |
| A Telegram alert says a source needs a look | Do what its "What to do" line says, then run `python manage.py health`. Picks that need that source stay off until it passes. |
| `odds-check` says The Odds API refused (HTTP 401) | Check `odds_api.key` in `config/secrets.toml`. If the key is right, the free plan may not allow past lists of games; that's fine, the check is optional. |
| `build-features` says "data/mlb.db has no games yet" | Run `python manage.py backfill` first. |
| `--check-leakage` says games "changed when rebuilt" | Something in the features peeks at the future. Don't train on them: copy the message into Claude. |
| `train` says "The features table doesn't exist yet" or "No features stored" | Run `python manage.py build-features` first. |
| `predict` says "The features changed since ... was trained" | The feature list changed after that model was saved. Run `python manage.py train` for a new model. |
| `predict` or `train` says "2026 is the final exam" | That's on purpose: nothing reads 2026 until the one-time final exam (`python manage.py train --final`). It ran on Dec 22, so run `git pull` to get the `models/registry.json` that records it. |
| `blend --save` says "the blend is frozen" | The paper test is running. The blend's weights change only between seasons; `python manage.py blend` without `--save` still writes the report. |
| `backtest` says "2026 is the final exam" | Pick development seasons, like `--from 2021 --to 2025`. 2026 is replayed once, by `train --final`, when its odds exist. |
| `backtest` says no development season has odds yet | The odds history is missing: run `python manage.py backfill-extra` (2025's free odds), then `backtest` again. |
| `gate` says NOT YET | Expected until the paper test has enough data: the report lists which bars passed and which can't be measured yet. |
| `train --final` says the exam "already ran" | That's on purpose: the final exam runs once. Its report is in `reports/`. |
| `promote` says the model is frozen | The paper test is running (`paper_test.start_date` in the settings). The Brief keeps the model fixed until it ends. |
| A job says another Project PS5 job "was still running ... gave up without changing anything" | Usually the other job was just slow; the job runs again at its next time. If it keeps happening, open Task Manager, end any `pythonw` that seems stuck and run the job again. |
| A Telegram alert says "the daily job failed" (or update, closing, results) | Run the job named in the alert again: repeating a job is safe. If it fails again, copy the alert and today's file in `logs\` into Claude and ask. |
| A Telegram warning says The Odds API has few credits left | Nothing if the month ends within a few days: closing prices for picks and leans come first. Otherwise check your plan at the-odds-api.com. |
| A Telegram alert says "the 3 PM picks ... weren't made by 3:30 PM" | Run `python manage.py daily` now (it still picks among the games that haven't started), then check that the laptop was on, awake and plugged in at 3 PM, and that `schtasks /Query /TN "Project PS5\daily"` shows the task. |
| `daily` says a date "hasn't come yet" | `--date` replays only past days. Leave it out to work on today. |
| The health check says players "have a temporary ID" | The Chadwick register wasn't loaded when the history was built, so today's starters can't find their history. Run `python manage.py backfill --redo`. |
| `odds` says a pick has started, was cancelled or doesn't exist | Use the number shown in today's picks, before that game's first pitch. |
| The 3 PM report says the odds budget refused a call | The month's credits are nearly used up. Closing prices for picks and leans come first; the report says what was skipped. |
| Anything else | Copy the whole message into Claude and ask. |

---

## Deeper guide

### How the code is laid out

`AGENTS.md` has the full folder layout. What Phase 0 built:

| File | What it does |
|---|---|
| `manage.py` | The one command file. `python manage.py --help` lists every command. |
| `src/config.py` | Loads `config/settings.toml` and `config/secrets.toml`, applies environment overrides, and checks that the money rules make sense. |
| `src/timeutil.py` | UTC, US Eastern and Manila time; each game's US baseball date; each US date's prediction moment. |
| `src/logs.py` | Plain-English logs to the screen and to `logs/<Manila date>.log`. |
| `src/db.py` | The two SQLite databases and the `job_runs` table. |
| `src/bot/send.py` | Sends Telegram messages to my chat ID only. |
| `src/doctor.py` | The doctor's checks. |
| `.claude/settings.json` | Stops Claude Code from reading or editing `config/secrets.toml`. |
| `.claude/skills/` | The `/phase` and `/wrap-up` shortcuts. |

What Phase 1 added, all in `src/data/`:

| File | What it does |
|---|---|
| `fetch.py` | Every download: a pause between calls to the same site, a few retries, and a copy kept in `data/raw/`. |
| `retrosheet.py` | Reads Retrosheet's season files into our tables. |
| `mlb_api.py` | The MLB Stats API: schedules, box scores, players, teams and ballparks, turned into the same tables. |
| `players.py` | The player ID map from the Chadwick register. |
| `parks.py` | One row per ballpark, and which games were at neutral sites. |
| `teams.py` | Retrosheet's team codes and MLB's team IDs, from `data/static/teams.csv`. |
| `link.py` | Gives each Retrosheet game MLB's game ID, ballpark and first-pitch time. |
| `checks.py` | The data checks and the data report. |
| `backfill.py` | `python manage.py backfill`, part by part, carrying on after a stop. |
| `show.py` | `python manage.py game`, one game in plain words. |
| `tables.py` | The history tables in `data/mlb.db`, and how rows are saved. |

What Phase 2 added, also in `src/data/`:

| File | What it does |
|---|---|
| `weather.py` | Open-Meteo's day-ahead forecasts for each game from 2024. |
| `odds_history.py` | The free 2025 odds set, decimal-odds math, links to our games and the coverage report. |
| `odds_api.py` | The Odds API: the credit counter, the coverage check and the paid month's download. |
| `backfill_extra.py` | `python manage.py backfill-extra`, part by part, carrying on after a stop. |
| `health.py` | `python manage.py health`: checks, incidents, alerts and which picks are off. |

What Phase 3 added, in `src/features/`:

| File | What it does |
|---|---|
| `timeline.py` | The walk through the dates that keeps the future out, and reading the history. |
| `shrink.py` | Blending numbers with what we knew before, and the as-of league averages. |
| `spec.py` | What a feature is: its name, meaning and reason sentence. |
| `pitchers.py`, `bullpen.py`, `team_offense.py`, `team_form.py`, `park_weather.py`, `context.py` | One feature group each. |
| `build.py` | `python manage.py build-features`: the features table, the readable views and the leakage check. |

What Phase 4 added, in `src/model/`:

| File | What it does |
|---|---|
| `dataset.py` | The features table as number arrays, with 2026 locked away until the final exam. |
| `metrics.py` | Log loss, Brier score, accuracy, calibration error and the paired bootstrap, each explained in one line. |
| `calibrate.py` | The sigmoid correction that keeps chances honest. |
| `baselines.py` | Always-home, Pythagorean, Elo with starters, and the logistic regression. |
| `train.py` | LightGBM, the tuning grids and the walk-forward windows, checked in code. |
| `explain.py` | The 2 or 3 reasons behind each chance. |
| `report.py` | The model report and its charts. |
| `registry.py` | Saved models, `promote` and `rollback`. |
| `predict.py` | Chances for stored games, and the log of predictions in `live.db`. |
| `jobs.py` | What `python manage.py train` and `models` do, step by step. |

What Phase 5 added, in `src/betting/` (and `src/model/exam.py`):

| File | What it does |
|---|---|
| `blend.py` | The blend: fitting it, success criterion 3, the blended chance and `blend --save`. |
| `edge.py` | Edge, the minimum odds worth taking, the price to use and the CLV of one side. |
| `stakes.py` | Fixed stakes rounded to 10 PHP, the book's minimum bet and the 6% daily cap. |
| `rules.py` | One day's strong picks, price checks and parlay, in a fixed order. |
| `leans.py` | Shadow leans: finding them, logging them in `live.db` and closing them. |
| `risk.py` | The bankroll, its biggest drop, the losing streak and both stop rules. |
| `backtest.py`, `backtest_report.py` | The day-by-day replay of a season and its report and charts. |
| `gate.py` | The go-live gate's four bars, PASS or NOT YET. |
| `jobs.py` | What `blend`, `backtest` and `gate` do, step by step. |
| `src/model/exam.py` | The 2026 final exam: the model part, then the market part, each once. |

What Phase 6 added, in `src/pipeline/` (and three live sources in `src/data/`):

| File | What it does |
|---|---|
| `sources.py` | Where each job's data comes from: live (MLB, Open-Meteo, The Odds API) or a replay (saved schedules, stored odds and weather), and which US date a job works on. |
| `daily.py` | The 3 PM job: games, starters, weather, odds, chances, the blend, picks, price checks, leans and their snapshots. |
| `update.py` | The hourly re-check: new starters, postponements and moved start times. |
| `closing.py` | The closing odds in at most 4 waves, planned again at every run. |
| `results.py` | Grading, CLV, the day's box scores into the history, and the stop-rule alert. |
| `book_price.py` | `python manage.py odds N PRICE`: my book's price, the new edge, and promoting a price check. |
| `ledger.py` | The paper test's bankroll and stop rules, worked out again from every settled bet. |
| `tables.py` | The live tables: games, odds, picks, updates, parlays, snapshots, closing waves, alerts. |
| `alerts.py` | The missed-run alert when the 3 PM picks weren't made by 3:30 PM (sent through the outbox since Phase 7). |
| `lock.py` | One job at a time: `data/job.lock`. |
| `tasks.py` | `python manage.py tasks`: the Windows Task Scheduler entries for the four jobs and the bot. |
| `src/data/starters_live.py` | Today's games and probable starters from MLB's schedule, and what changed since the last look. |
| `src/data/odds_live.py` | Live odds from The Odds API, inside the monthly credit budget. |
| `src/data/weather_forecast.py` | Today's day-ahead forecast at each ballpark. |

What Phase 7 has added so far (Myyo approved the message mock-ups on Dec 22):

| File | What it does |
|---|---|
| `src/bot/messages.py` | Every Telegram message, as approved: the 3 PM message (short team names, a Low, Medium or High confidence on each pick), updates and postponements, the results, the weekly summary, the stop-rule alerts and the failed-job alert. |
| `src/bot/outbox.py` | The outbox: each message is saved, sent once, and tried again if sending failed. |
| `src/bot/notify.py` | Hands the jobs' messages and alerts to the outbox. |
| `src/bot/commands.py` | The Telegram commands and their replies, for my chat only (`python manage.py ask` tries one here). |
| `src/menu.py`, `PS5.bat` | `python manage.py menu`, the numbered menu; `PS5.bat` opens it with a double-click. |
| `src/pipeline/launch.py` | `python manage.py launch-check`: is everything set for the paper test? |
| `src/bot/listener.py` | `python manage.py bot`: reads my commands from Telegram and answers them, and every minute sends the messages Telegram didn't take earlier. |
| `src/pipeline/weekly.py` | The weekly summary's numbers (`python manage.py weekly`). |
| `src/pipeline/paper_test.py` | The paper test's own numbers from `live.db`: its day, the record, and the go-live gate's four bars (for `/stats` and `gate`). |
| `src/pipeline/bet_log.py` | `python manage.py placed`, `skip` and `note`: my own record of what I did with each pick. |
| `src/betting/behaviour.py` | The overbetting warnings: a bigger stake than suggested, a bet the plan didn't suggest, a 4th bet in a day, stakes over the daily cap, a bet while paused, and chasing after a loss. |

Tests mirror the code: `src/config.py` is tested by `tests/test_config.py`, `src/data/retrosheet.py` by `tests/test_data_retrosheet.py`, and so on. Saved sample data for tests goes in `tests/samples/`; the Retrosheet, MLB and Chadwick samples there are made up in each source's real layout, and each folder's README says what's in it.

### Settings, and overriding them

Every normal setting is in `config/settings.toml`, with a one-line comment each, including every number from the Brief's money rules and success criteria. Change a success-criteria bar only with a dated entry in `docs/decisions.md`, written before you see the results it affects.

Code reads a setting like `config.settings.money.min_edge`. Asking for a setting that doesn't exist gives an error naming it, and settings that would break the money rules (such as `min_edge = 3` instead of `0.03`) are refused when the settings load.

An environment variable overrides any setting or secret. Its name is `PS5_` plus the section and key in capitals, joined by underscores:

| Setting or secret | Environment variable |
|---|---|
| `[money] min_edge` | `PS5_MONEY_MIN_EDGE` |
| `[money.stops] max_drawdown` | `PS5_MONEY_STOPS_MAX_DRAWDOWN` |
| `[telegram] bot_token` | `PS5_TELEGRAM_BOT_TOKEN` |

In PowerShell, `$env:PS5_MONEY_MIN_EDGE = "0.04"` overrides it for that window only. The cloud version (version 2) will use this for its secrets. The doctor counts the overrides it sees and warns about a `PS5_` name that matches nothing, which is usually a typo.

### Secrets stay secret

- `config/secrets.toml` is in `.gitignore`, and `.claude/settings.json` denies Claude Code's file tools access to it. That deny rule guards against accidents; it doesn't stop a program from reading the file, which is how our own code gets the values.
- `config/secrets.example.toml` holds the same names with fake `PASTE-...` values. A value still starting with `PASTE-` counts as missing.
- Code gets a secret with `config.secrets.require("telegram.bot_token")`. A missing one stops with a message naming it and saying where it goes.
- Printing the secrets object shows only how many are present. Log lines and `job_runs` messages pass through `config.secrets.redact()`, which replaces any secret value with `***`, so a token inside a web address never lands in a log.

### Time

- We store every time in UTC and show Manila time. Manila is UTC+8 all year; US Eastern is UTC−4 in summer and UTC−5 in winter, so Manila is 12 hours ahead in summer and 13 in winter.
- A game's **US baseball date** is its date at the ballpark. A 7:10 PM game in New York on 1 April starts at 7:10 AM on 2 April in Manila, but it's a 1 April game.
- The **prediction moment** for a US date is 07:00 UTC that day: 3 PM Manila, 3 AM US Eastern in season. It's the Prediction contract in `AGENTS.md`, so it's a fixed rule in `src/timeutil.py`, not a setting.
- `slate_date()` gives the US date whose picks are current: a new slate starts at 3 PM Manila each day.

### Databases

- `data/mlb.db` holds history (from Phase 1). `data/live.db` holds this season's games, picks, leans, bets, odds and job runs, kept under 50 MB (`paths.live_db_max_mb`) so it can move to the cloud in version 2.
- `job_runs` records every run of a command or job: what ran, for which US date, when it started and ended (UTC), whether it went well, a one-line summary or the error, and which computer ran it. Every column is explained in [docs/data_dictionary.md](docs/data_dictionary.md).
- The doctor creates both files if they're missing; making them again never deletes rows. Neither file goes to GitHub. To move data to your partner's laptop, close everything that uses it, then copy the `data/` folder (a zip on Google Drive or a USB stick).

### Game history (Phase 1)

- **Where it comes from.** Retrosheet's season files give every game: line scores, starting lineups, and every batting and pitching line. MLB's schedule adds its game ID (gamePk), the ballpark and the first-pitch time. The Chadwick register links Retrosheet's player IDs to MLB's. MLB's box scores, turned into the same tables, are used for this season's games from Phase 6 on.
- **IDs.** A game is known by a Retrosheet-style ID, like `NYA202404010` (home team, US date, game number), a player by his MLB ID, a team by its MLB team ID and a ballpark by its MLB venue ID. Every table and column is in [docs/data_dictionary.md](docs/data_dictionary.md).
- **What's left out.** Spring training, exhibitions and All-Star games. Postponed games appear once, on the day they were made up. A suspended game keeps the day it began, and `completed_us_date` says when it finished, since its result isn't known before then.
- **Official numbers.** Where Retrosheet lists its own count and the official one, we keep the official one, to match MLB's box scores.
- **Home team.** The team whose ballpark it is, as Retrosheet records it. In 36 games moved to the visitors' park (most of them in 2020), the visitors still batted last and MLB calls them the home team; we keep the park's team as home and set `home_bats_first`. Odds are matched to games by team names, never by which side is home.
- **Checks.** About 2,430 regular-season games a season (898 in 2020), no team playing two games at once outside a doubleheader, runs by inning that add up, two starters and two full lineups per game, and 9 scheduled innings (7 in 2020 and 2021 for doubleheader games, and for a game played the day a suspended game between the same teams finished). The data report lists every problem and note, and explains each season's game count.
- **Ballparks.** MLB gives each park's location, elevation, roof and the direction from home plate to center field. `data/static/parks.csv` fills the gaps (14 parks so far, with sources in its notes). A park where no team played 10 games in a season is a one-off neutral site, and `games.neutral_site` marks every game away from its home team's home parks: the one it used most that season, plus any with 10 or more home games (so Toronto's 2021 games in Dunedin and Buffalo are home games).
- **MLB's box scores against Retrosheet.** On 30 real games every row matched except four known gaps, which Phase 6's parity test leaves out: double plays (MLB's box scores have none), runners left on base in extra innings (MLB counts the automatic runner), the last half-inning of a rain-shortened game, and day or night on suspended games.

### Weather, odds history and data health (Phase 2)

- **Weather.** `src/data/weather.py` fills the `weather` table from Open-Meteo's Previous Runs API, which keeps old forecasts by how far ahead they were made. We use the value forecast 24 hours ahead of first pitch, which was out by 07:00 UTC on the game's date (the prediction moment) for every MLB start time. Games before 2024 have no weather row (Open-Meteo's archive starts then), which the model treats as missing, never as zeros. Domes get "roof closed" and neutral values (22 °C, 50% humidity, no wind, no rain). A retractable roof is "unknown", because the team decides after the prediction moment. Wind comes as the direction it blows from; `wind_out_kmh` is the part blowing out toward center field (below 0 is blowing in). Open-Meteo's archive has no rain chance, so we keep the forecast rain amount over the first 3 hours. Live picks (Phase 6) read today's day-1 values from the same API, so the model always sees forecasts made the same time ahead as the ones it learned from.
- **Odds history.** `src/data/odds_history.py` fills `odds_history`. The free 2025 set is the market's consensus (each bookmaker's margin taken out, then the middle of 12 to 17 bookmakers) at the opening and the close; its opening prices stand in for 3 PM in 2025. Its totals have the opening line but no opening price. Moneyline rows name the team the price backs, so they read right whichever team a source calls home. Rows link to our games on the date and the two teams; doubleheaders pair up by start time, and a suspended game matches on the day it ended.
- **The Odds API's past odds** (`src/data/odds_api.py`) are built but not run: one snapshot at 07:00 UTC for every regular-season day of 2021–2024 and 2026, from Pinnacle and 9 other bookmakers (20 credits a day, about 18,600 in all). It only runs with `python manage.py backfill-extra --paid-odds`, keeps each day in `data/raw/odds_api/` so a stop never costs twice, and stops before 20,000 credits (`odds_api.history_credit_limit`). Its terms let us keep the data.
- **Data health.** `src/data/health.py` checks that each source answers, is fresh and has normal values (no negative runs, odds between 1.01 and 50, weather a person could stand in). A failure opens an incident in `live.db`, which turns off the picks that need that source: everything for MLB, The Odds API or the history, totals only for the weather. A warning (like The Odds API's credits running low) alerts without turning picks off. The daily job (Phase 6) runs these checks first, and the go-live gate counts the incidents.

### Features without future leakage (Phase 3)

- **The walk** (`src/features/timeline.py`). Every feature group keeps a running memory of finished games. The walk goes through the US dates in order: first every game of a date gets its numbers, and only then are that date's finished games added to the memory (a suspended game on the day it ended). So a game sees exactly the games finished on earlier dates, game 2 of a doubleheader never sees game 1, and training, `--date` replays, the leakage check and (from Phase 6) the live picks all use the same code. In history the starters are the actual ones, which the Prediction contract allows; live picks use the probable ones.
- **The groups.** `pitchers.py` (each starter's strikeout, walk and home-run rates over his last 5 starts, this season and last; rest; batters faced in his last start, our stand-in for his pitch count; hand; opener and little-data flags; rolling game scores), `bullpen.py` (30-day FIP and runs allowed; batters faced over 1, 3 and 5 days; top relievers used yesterday), `team_offense.py` (wOBA and strikeout rate over 60 days against today's starter's hand), `team_form.py` (Elo, run difference, home and road records, rest, time zones, Pythagorean win rate), `park_weather.py` (park factor, elevation, roof, and the day-ahead weather for totals) and `context.py` (season timing, the kind of game, rule-change eras). `docs/data_dictionary.md` explains every feature, with the sentence a pick's reasons will use.
- **Shrinkage** (`shrink.py`). Early in a season a few games can look extreme by luck, so each number is blended with what we knew before: shrunk = (n × this season + k × the prior) ÷ (n + k), where n is the data behind it and k a setting under `[features.shrink]`. Starters, bullpens and team hitting blend last season toward the league, this season toward that, and the recent window toward the season. League averages are rebuilt as of each date the same way.
- **Our sources keep no pitch counts**, so batters faced stands in for pitches thrown. 2015 has no season before it, so it's a warm-up season for the model.

### Models without peeking (Phase 4)

- **Walk-forward testing** (`src/model/train.py`). To predict a season S, each setting of a small fixed grid is trained on 2016 to S-2 and scored on S-1; the best is calibrated on those S-1 predictions, retrained on 2016 to S-1 and predicts S once. Older seasons count less (× 0.8 a season). `windows()` checks every range in code, and `src/model/dataset.py` leaves 2026 out of its database query unless the final exam asks for it. 2015 is only a warm-up for the features, so training starts in 2016.
- **Two models.** LightGBM (small, slow-learning trees on every feature plus the home-minus-away gaps) and a logistic regression on 10 home-minus-away numbers. LightGBM is kept only if its walk-forward log loss is lower.
- **Baselines** (`baselines.py`), fitted on the same seasons: always the home team, the Pythagorean win rate head to head, Elo with FiveThirtyEight's starting-pitcher adjustment, and the market's own no-vig chance at 3 PM where we have odds (2025 for now).
- **Calibration** (`calibrate.py`): 2 numbers fitted on the season before, so 60% means 60%. Sigmoid rather than isotonic, because one season of near-coin-flip games would turn an isotonic curve's steps into noise.
- **Saved models** (`registry.py`): `models/registry.json` and a folder per version with plain files (LightGBM's own text format or JSON, never pickles), so a reloaded model gives exactly the same chances. Each folder also keeps every walk-forward chance in `walk_forward.csv` for Phase 5.
- **Reasons** (`explain.py`): LightGBM splits each chance into one push per input (its built-in SHAP values); the logistic regression's pushes are weight × value. The 3 features that pushed hardest toward a side fill their sentences from `docs/data_dictionary.md`, with the other team's number in brackets.
- **The first real run** (Dec 21, `reports/model_report_ml-20261221-1.md`): the logistic regression won (log loss 0.6748 against LightGBM's 0.6754), and success criterion 2 is not met: it beat Elo with starters by only 0.0007 a game, a range that includes zero. The report says so plainly.

### The blend, the money rules and the backtest (Phase 5)

Every rule below was written into `docs/decisions.md` before the blend, the backtest or the gate first ran on real data.

- **The blend** (`src/betting/blend.py`): the home team's chance = logistic(intercept + market weight × logit(the market's no-vig chance at 3 PM) + model weight × logit(the model's chance)), fitted by maximum likelihood on every development game with odds. The model's chances come from its walk-forward file, so none saw its own season. Success criterion 3 is read season by season: met when every season's model weight is above zero with its whole 95% range above zero, not met when a range is wholly below zero, and otherwise "can't tell", which leaves it to the paper test. The pooled fit becomes `[blend]` only with at least 1,000 games and a model weight above zero. The first fit, on 2025's 2,477 games: model weight +0.229 (95% range -0.285 to +0.744, so can't tell yet), market weight 0.704, intercept +0.077. Since Dec 22 the blend for picks has no home bonus (`blend.home_bonus = false`): the intercept is fixed at 0, because fitted on one season it made nearly every pick a home team and its range (-0.009 to +0.162) included zero. Refitted that way: market weight 0.836, model weight +0.149. Criterion 3's test keeps its intercept, so its numbers above don't change (`docs/decisions.md`).
- **Prices and edge** (`edge.py`): the price is my book's once I type it in, else the reference (the median bookmaker at 3 PM; for 2025, the fair opening price) × 0.97. Edge = blended chance × price − 1; strong from 3%. The minimum odds, (1 + 0.03) ÷ blended chance, are shown rounded up to the next 0.01, so any price at or above the number shown clears 3%.
- **One day's plan** (`rules.py`): strong picks with known starters, best edge first (ties by first pitch, then game ID), one side per game and market, at most 3 a day and 2 a game, within the 6% cap; then up to 3 price checks; then at most one parlay from the best pick of each of 2 or 3 games. Nothing on a paused day or after a failed health check.
- **Stakes and stop rules** (`stakes.py`, `risk.py`): 1% of the starting bankroll, rounded to the nearest 10 PHP; the cap is 6% of the current bankroll. A bankroll at or below 75% of the start pauses everything until I restart it; 5 lost single picks in a row (by first pitch) pause picks until the self-review.
- **Shadow leans** (`leans.py`): for every game and market, the side where the model's own chance is at least 1 point above the market's 3 PM no-vig chance, with CLV = closing no-vig chance − 3 PM no-vig chance. The paper test logs them in `live.db`; backtests keep theirs in memory.
- **The backtest** (`backtest.py`): each season with odds is replayed day by day from the starting bankroll. At the start of each month the blend is refitted on earlier games only, market-only until 1,000 exist, so 2025's picks start in July. Bets settle with the real results; CLV at a bet's price = price × closing no-vig chance − 1. 95% ranges come from 2,000 resamples (seed 2027). Flat baselines bet every home team and every favorite at the same prices, and the same season is replayed at 4% and 5% worse prices. 2025 (Dec 22): 188 strong picks, ROI +6.6% (likely -10.3% to +22.7%), picks' CLV -0.14% (-0.84% to +0.63%); 1,988 shadow leans with CLV +0.73 points (+0.63 to +0.84). Rerun without the home bonus (`reports/backtest_2026-12-22_no_home_bonus.md`): 7 strong picks (6 away), 2 won, ROI -10.9% (likely -100% to +110%), picks' CLV +2.74% (-1.90% to +8.17%); the shadow leans don't depend on the blend, so they're the same. Most days now have price checks and no strong picks. At 4% and 5% worse prices the ROI was -2.7% and -9.5%. 185 of the 188 picks were home teams, which points to 2025's strong home record (through the blend's intercept) more than to the model.
- **The gate** (`gate.py`): (a) shadow leans' CLV above zero with its 95% range; (b) CLV at my logged book prices above zero with its range, over at least 100 prices; (c) the model's average chance for its favored side within 3 points of how often that side won; (d) on time on 95% of game days, closing prices for 90% of games and no data incident in 14 days. PASS needs all four; profit is shown but never decides.
- **The final exam** (`src/model/exam.py`): `train --final` doesn't retrain (the saved model was already trained through 2025). The model part ran once on Dec 22 on all 2,469 games of 2026: log loss 0.6825 against Elo with starters' 0.6814 (gain -0.0011, range -0.0034 to +0.0014), so criterion 2's 2026 part is not met. It still beat always-home and Pythagorean. It also gave home teams 54.7% on average while they won 52.9%: it was calibrated on 2025, a strong year for home teams (54.3%). The result is recorded in `models/registry.json`, so it can't run twice; the market part runs once when 2026's odds exist.

### The daily pipeline (Phase 6)

- **What is known when.** Every job follows the Prediction contract. The 3 PM job uses results of earlier US dates, the announced probable starters, forecasts made 24 hours ahead and odds posted before 3 PM. Live picks skip a game whose starter isn't announced, a game already under way, and a game MLB lists as postponed, cancelled or the end of a suspended game.
- **Live or replay** (`sources.py`). Without `--date`, a job works on the current slate: the US date whose 3 PM has passed (a start up to 15 minutes early counts). With `--date` it replays a past day into `data/replay.db`. A replay uses MLB's schedule for that day, with each game shown as it was before first pitch, plus the odds and weather stored in `data/mlb.db`. For 2025, the opening prices stand in for 3 PM. A replay never changes `data/mlb.db` or `live.db`.
- **The 3 PM job** (`daily.py`):
  - The steps run in this order: health checks, the slate, which games can have a pick, the model, the weather, one odds call, chances, the blend, the day's plan, leans.
  - Everything is saved in one go: one `days` row per US date, the picks and price checks, the parlay, the shadow leans, a snapshot of each one's features, odds and model version, and every game's 3 PM prediction.
  - A second run finds the day's row and changes nothing. A day blocked by bad data is tried again on the next run.
- **Updates** (`update.py`):
  - The job compares MLB's listing with the last look.
  - A new starter re-runs that game. A fresh quote is used if the budget allows, otherwise the 3 PM one. The pick becomes "still good" or "changed", with the new chance and edge.
  - A postponement or cancellation cancels the game's picks, and they're graded void.
  - MLB moves a rained-out game's official date to its make-up day. The game still counts as postponed on the day it was listed (found by the real replays, see `docs/decisions.md`).
- **Closing waves** (`closing.py`):
  - Games that start at the same time share a wave. While there are more than 4 waves, the two neighbouring waves that make the shortest wave join.
  - A wave is taken 5 minutes before its first game, by one call filtered to start times from that moment on.
  - The plan is made again at every run, so moved and postponed games follow.
  - A run waits for a wave that's due before the next run, letting go of the job lock while it waits.
- **Results** (`results.py`):
  - Picks are graded as "action": a pick stands even if a starter changed.
  - Moneyline: a tie, postponement or cancellation is void. Totals: exactly the line is a push, and a game cut short is void.
  - CLV is measured at the last closing price taken before first pitch.
  - Yesterday's box scores go into `data/mlb.db` through the same internal format as Retrosheet's, so tomorrow's features see them.
  - The bankroll is worked out again from every settled bet (`ledger.py`), and a stop rule sends one alert.
- **My book's price** (`book_price.py`): the edge is worked out again at my price. A price check that reaches 3% becomes a strong pick if the day still has room (3 picks, 2 a game, the 6% cap). Every price is logged for go-live bar 4b.
- **The odds budget** (`src/data/odds_live.py`): about 10 credits a day (2 at 3 PM, up to 4 closing waves of 2), counted from our own calls and kept under 400 a month. Calls for picks and leans come first when credits run short.
- **The parity test** (`tests/test_data_parity.py`): 20 real games from May 2026 are read from both Retrosheet and MLB's box scores. Both sources must give the same game facts and identical features, which covers 1,409 numbers.
- **On the laptop** (`tasks.py`, `lock.py`, `alerts.py`):
  - Task Scheduler runs `pythonw.exe manage.py <job>` at the times in `[pipeline]`, waking the laptop and catching up on missed starts. Since Phase 7 it also starts `manage.py bot` every 5 minutes (skipped while the bot runs; it doesn't wake the laptop).
  - Live runs take `data/job.lock`. A job that finds it taken waits up to `pipeline.lock_wait_minutes` (20).
  - The first update, closing or results run after 3:30 PM sends one missed-run alert if a game day has no 3 PM run.

### Telegram messages and commands (Phase 7)

- **One place for the words** (`src/bot/messages.py`): every message and command reply, as approved in the mock-ups, in plain text with short team names.
- **The outbox** (`src/bot/outbox.py`): each message is saved under a key that names what it's about (`daily:<US date>`, `update:<id>`, `results:<US date>`, `weekly:<Monday>`, `alert:...`) and sent once. If Telegram can't be reached, the next jobs try again for 12 hours, with a "Sent late" line on top. A replay's message is only shown, unless `--send` asks for it.
- **Alerts** go through the outbox too: a broken source (the health check), the missed 3 PM run, a job that stops with an error (sent at once, once a job and day), low odds credits (counting our own monthly budget) and the stop rules (once each time one fires).
- **Commands** (`src/bot/commands.py`): only my chat ID gets an answer. The numbers mean the latest 3 PM message: the current slate, or the last earlier day with games if today's run hasn't happened. A command that writes takes `data/job.lock` like the jobs, but waits only `pipeline.command_wait_minutes` (2) for a running job. Bad input gets a reply that shows how to send it; an unexpected error gets a short apology, with the details in the log.
- **The listener** (`src/bot/listener.py`, `python manage.py bot`): long polling, so each request to Telegram waits up to 25 seconds for a message and no web server is needed. The number of the last message handled is saved in `data/telegram_offset.txt` before its command runs: if the laptop dies mid-command, that command is lost rather than done twice (a bet logged twice is worse than one to resend). Every minute, if no job is running, it sends the outbox's waiting messages. `data/bot.lock` keeps it to one listener; if Telegram says another program reads the same bot's messages, this one stops. `--replay 2025-07-02` rehearses the commands on a replayed day in `data/replay.db`, and `--once` answers what's waiting and stops.
- **The launch** (`src/pipeline/launch.py`): `paper_test.start_date` is Opening Day 2027 as MLB lists it (Wed 24 Mar, US date), for 8 weeks. `launch-check` asks MLB for the season's first day (`seasons/2027`) and the games listed on our start date, fresh each time, because the lockout can move them. The results job judges the go-live gate once the paper test's last US date has its results, and sends the verdict once (key `gate:<first day>`), with the report in `reports/`. Bar 4d counts a game day as on time only when its run was saved by 3:30 PM and its 3 PM message (picks or "no picks") reached Telegram by then; a replay, which sends nothing unless asked, counts the saved run alone.
- **Commands in the cloud (version 2, Phase 9)**: GitHub Actions runs jobs on a schedule and keeps nothing running between them. Each scheduled run will read the new messages first and answer them, so a reply can wait until the next run (up to an hour at night). Telegram keeps unread messages for 24 hours, so none are lost.
- **The paper test's own numbers** (`src/pipeline/paper_test.py`): from the start date, 8 weeks of US dates. The gate's bars come from `live.db`: (a) the saved shadow leans' CLV, (b) the CLV at my logged book prices, (c) the model's favored side over every finished game with a logged 3 PM prediction, (d) game days whose 3 PM run was saved by 3:30 PM, finished games with a closing price, and broken-source incidents in the last 14 days. `/stats` shows them so far, and `python manage.py gate` judges them once the test has started.

### Logs

Each command writes plain-English lines to the screen and to `logs/<Manila date>.log`, for example `logs/2027-04-01.log`, with Manila times. Failures are logged too, and each daily job's report is copied into the log, so you can see later what a scheduled job did: it runs without a window.

### Tests

`python manage.py test` runs pytest. Two rules hold for every test (see `tests/conftest.py`): any internet connection fails loudly, and each test gets its own throwaway project folder with fake secrets, so it never touches your real settings, secrets, databases or Telegram.

### `manage.py` and the virtual environment

If a `.venv` folder exists and `manage.py` was started by another Python, it re-runs itself with `.venv`'s Python, so nobody has to activate anything. Set `PS5_NO_VENV_SWITCH=1` to turn that off. Expected problems (a missing secret, Telegram refusing) end with a short plain message; anything unexpected prints the full details and asks you to paste them into Claude.

### Partner checks for Phase 0

1. On github.com, `config/secrets.toml` doesn't exist, and `.gitignore` lists `config/secrets.toml`, `/data/*` and `/logs/` (the leading `/` means the top-level folders, so our code in `src/data/` is still committed; `!/data/static/` keeps our small hand-written files). `tests/test_repo_files.py` checks the same with git.
2. An environment variable really overrides a setting: in PowerShell, `$env:PS5_MONEY_MIN_EDGE = "0.04"`, then `python manage.py doctor` says "1 overridden by environment variables" (and `tests/test_config.py` covers it). Close the window afterwards.
3. On your own laptop, clone the repo and follow this README until `python manage.py doctor` is all green.

### Partner checks for Phase 1

After `python manage.py backfill` has finished on one laptop:

1. Open `reports/data_report_<date>.md`. Each season's regular-season games should be close to 2,430 (898 for 2020), and every season should say OK, or have its problem explained in the report or in `docs/decisions.md`.
2. Pick three games, ideally one from 2020 or 2021, one doubleheader and one recent game. For each, run `python manage.py game <game ID>` (game IDs look like `NYA202404010`), open the mlb.com link it prints, and check that the final score, both starting pitchers and both lineups match.
3. Run `python manage.py backfill` a second time: it should finish in seconds, say every season was already done, and the report's numbers shouldn't change.

### Partner checks for Phase 2

1. The odds math: in `tests/test_data_odds_history.py`, `test_american_odds_become_decimal_odds` should say +150 becomes 2.50 and -200 becomes 1.50. Check by hand: +150 wins 150 on 100, so 100 returns 250 (2.50); -200 wins 100 on 200, so 200 returns 300 (1.50).
2. The wind math: in `tests/test_data_weather.py`, `test_wind_from_home_plate_toward_center_field_counts_as_blowing_out`. Fenway's center field is to the north-east (45°), so wind from the south-west (225°) blows from behind home plate toward center field: fully out. Wind from 45° blows in.
3. The odds of 3 games against the saved file. The phase asks for 3 games' 3 PM prices against The Odds API's saved answers, which only exist once the paid month is bought, so for now check 2025, where the opening price stands in for 3 PM:
   - Open `data/raw/odds/free_2025/mlb_2025_closing_odds.csv` in Excel and pick 3 rows, ideally one doubleheader game.
   - Run `python manage.py game <game ID>` for each. A game ID is the home team's code, the date and 0 (or 1 and 2 in a doubleheader): `NYA202504010` is the Yankees' home game on April 1, 2025. `data/static/teams.csv` lists the codes.
   - Its `free_2025, consensus, opening` line should show the home team at 1 ÷ `open_home_win_prob` and the away team at 1 ÷ (1 − `open_home_win_prob`); the `closing` line the same with `close_home_win_prob`, the totals line `close_total` with the over at 1 ÷ `close_over_prob`, and the opening totals line `open_total`.
4. Run `python manage.py health --test-alert` and check the practice alert arrives on Myyo's phone.

### Partner checks for Phase 3

1. The leakage test: `python manage.py test -k features` passes (it includes the leakage tests), and `python manage.py build-features --check-leakage 20` says all 20 games rebuilt exactly.
2. One pitcher's "last 5 starts" by hand: run `python manage.py build-features --game <game ID>` for a game of your choice. At the bottom, each starter's last 5 starts are listed with batters faced, strikeouts, walks and home runs. Add up his strikeouts and batters faced with a calculator: strikeouts ÷ batters should equal the "before shrinking" line. Then check two of those starts against the box scores on mlb.com.

### Partner checks for Phase 4

1. The date ranges: open `src/model/train.py` and read `windows()`. For a test season S it must return tuning-training seasons that end at S-2, the tuning season S-1, and training seasons that end at S-1; it raises an error if any range reaches S or the final exam season. Then read `test_training_and_tuning_never_see_the_test_season_or_2026` in `tests/test_model_train.py`, which logs every range the trainer reads, and run `python manage.py test -k model`.
2. 2026 stays locked until the final exam: `python manage.py test -k locked` runs `test_the_final_exam_season_is_locked_until_final`. (Before the exam ran on Dec 22, `python manage.py predict --date 2026-07-04` refused with "2026 is the final exam"; now it works.)
3. Open `reports/model_report_<version>.md` and check one number by hand: in "Log loss by season", the counted-seasons row is the average over 2019 and 2021–2025 weighted by games.


### Partner checks for Phase 5

1. The worked examples against a calculator. 0.53 × 1.95 − 1 = 0.0335, a 3.35% edge; 1.03 ÷ 0.53 = 1.9434, shown as 1.95 (1.94 would give only 0.53 × 1.94 − 1 = 2.82%); and the reference price made 3% worse: 1.95 × 0.97 = 1.8915. The same numbers are in `tests/test_betting_edge.py` (`test_the_worked_edge_example`, `test_the_worked_minimum_odds_example_is_shown_rounded_up` and `test_the_reference_price_is_made_three_percent_worse_until_my_book_price_comes`). Run `python manage.py test -k "worked or reference_price"`.
2. The stop rules fire at exactly 25% and 5 losses. In `tests/test_betting_risk.py`, `test_stop_1_fires_at_exactly_25_percent_below_the_start` leaves picks on at 7,501 PHP (24.99% below 10,000) and pauses them at exactly 7,500; `test_stop_2_fires_at_exactly_5_losses_in_a_row` leaves picks on after 4 losses and pauses them at the 5th. The backtest's versions are in `tests/test_betting_backtest.py`: `test_the_bankroll_stop_ends_the_seasons_betting_at_exactly_25_percent` and `test_five_losses_in_a_row_skip_the_next_game_day`. Run `python manage.py test -k "stop_1 or stop_2 or bankroll_stop or five_losses"`: 4 tests, all passing.
3. One backtest number by hand: open `reports/backtest_2026-12-22_bets.csv` in Excel, keep the rows whose `kind` is `single`, and add up `profit` (about +1,247 PHP) and `stake` (18,800 PHP). Profit ÷ stake should match the report's ROI of +6.6%.

### Partner checks for Phase 6

1. First-pitch times in Manila. The cloud's replays of these days are in `reports/replays_2026-12-22.md`. On the laptop, after the backfill, run `python manage.py daily --date 2025-07-01` and `python manage.py daily --date 2025-07-02`, then check two games on mlb.com:
   - A night game: Miami vs Minnesota on 1 July 2025 started at 6:40 PM in Miami (US Eastern). It must show as 6:40 AM Wed 2 Jul.
   - A game after midnight in Manila: Pittsburgh vs St. Louis on 2 July 2025 started at 12:35 PM in Pittsburgh. It must show as 12:35 AM Thu 3 Jul.
   - US Eastern is 12 hours behind Manila in summer.
2. No duplicate picks:
   - Run `python manage.py daily --date 2025-08-10` twice. The second run must start with "These picks were already made by an earlier run; this run changed nothing" and show the same picks.
   - Open `data\replay.db` in DB Browser for SQLite (free) and look at the `picks` table: each pick appears once.
   - Run `python manage.py test -k "twice or once"` too.
3. Task Scheduler on the laptop:
   - Run `python manage.py tasks` and add the entries it prints (the four jobs, and since Phase 7 the bot).
   - Then run `schtasks /Query /TN "Project PS5\daily" /V /FO LIST`. It should show the next run at 3:00:00 PM, "Wake the computer" on, and the command ending in `pythonw.exe`.
   - On a game night, check `logs\<date>.log` the next morning: there should be a closing run every 15 minutes and an update every hour.

### Partner checks for Phase 7

These need the laptop with the real secrets. Replays write only `data\replay.db`, and every replayed message and reply starts with "REPLAY of a past day, not real picks."

1. Another Telegram account gets no reply:
   - Start the bot: `python manage.py bot` (Ctrl+C stops it later).
   - From a second Telegram account (a friend's phone is fine), send the bot `/today` and `/stats`.
   - No reply may come. Today's `logs\<date>.log` must say "Ignored a message from another chat" for each.
2. `/odds` and `/placed` write the right rows:
   - `python manage.py daily --date 2025-07-02` makes that day's replayed picks.
   - `python manage.py bot --replay 2025-07-02`, then from your own Telegram send `/today`, `/odds 4 2.15` and `/placed 1 3.10 100`.
   - Open `data\replay.db` in DB Browser for SQLite. In `book_prices`, a new row has price 2.15 for that day's pick number 4. In `bets`, a new row has odds 3.10 and stake 100 for pick number 1.
3. The bot comes back by itself: after adding the Task Scheduler entries, end the `pythonw` process in Task Manager. Within 5 minutes, `/today` gets an answer again.
4. `python manage.py launch-check`: only the lines you expect are red or yellow (on Dec 22: the model isn't promoted yet, and totals aren't built).

---

## Data credits

- The information used here was obtained free of charge from and is copyrighted by Retrosheet. Interested parties may contact Retrosheet at www.retrosheet.org.
- Player IDs come from the [Chadwick Baseball Bureau](https://github.com/chadwickbureau/register) register, used under the Open Data Commons Attribution License.
- Game IDs, schedules, teams, ballparks and this season's box scores come from the MLB Stats API, for individual, non-commercial use under [MLB Advanced Media's notice](http://gdx.mlb.com/components/copyright.txt).
- A few ballpark elevations in `data/static/parks.csv` were read from the [AWS Terrain Tiles](https://registry.opendata.aws/terrain-tiles/) (Mapzen), which combine public elevation data such as the USGS's.
- [Weather data by Open-Meteo.com](https://open-meteo.com/), under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), used within its free non-commercial terms (under 10,000 calls a day).
- 2025 odds: "MLB 2025 Closing Odds and Run Line Results" by minmaxxxer on [Hugging Face](https://huggingface.co/datasets/minmaxxxer/mlb-closing-odds-2025), under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). We store its moneyline and totals as rows of our own table.
- Live and past reference odds come from [The Odds API](https://the-odds-api.com/), whose terms let us store its data for personal use.
