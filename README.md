# Project PS5

Project PS5 is our personal MLB picks assistant. Each day at 3 PM Manila it will look at the day's games, compare a machine-learning model with the betting market, and send at most 3 strong picks to my Telegram. It only suggests: it never places bets, logs in to betting sites or moves money. It runs on paper (no real money) until the go-live gate passes.

- The rules for the whole project are in [AGENTS.md](AGENTS.md), the Project Brief.
- Where the build stands is in [PROGRESS.md](PROGRESS.md), and the work diary is [LOG.md](LOG.md).
- Each phase's instructions are in [phases/](phases/), and the full plan is [docs/master-prompt.md](docs/master-prompt.md).

**Status:** Phases 0 (setup) and 1 (game history) are built. Next: Phase 0's laptop checks, then the first real backfill on the laptop and Phase 1's checks (see Done when in [PROGRESS.md](PROGRESS.md)).

---

## Beginner guide (Windows)

You type the commands below in PowerShell, inside the `mlb-picks` folder. Each block is one command per line.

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

`health` checks every data source (MLB, the weather forecast, The Odds API, the stored history, the live database and Telegram) and prints one line each. A broken source sends you a Telegram alert that says what broke, what it means and what to do, and turns off the picks that need it until a later check finds it working; then a second message says it's fixed. `python manage.py health --test-alert` sends a practice alert, so you can see alerts reach your phone.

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

### If something goes wrong

| What you see | What to do |
|---|---|
| `py` or `python` "is not recognized" | Install the Python install manager (step 1), then close and reopen PowerShell. |
| `py list` says it "can't open file" | An older Python launcher is in the way. Click Start, open Installed apps, search for "Python launcher" and uninstall it, then reopen PowerShell and try again. |
| The doctor says Python 3.13 or another version | `py install 3.12`, then `Remove-Item -Recurse -Force .venv` and make `.venv` again (step 1). |
| "A package is missing" | `.venv\Scripts\python -m pip install -r requirements.txt` |
| "The secret ... is missing" | The message names the secret and where it goes; see step 2. |
| "Telegram can't find your chat" | Open your bot in Telegram, press Start, and check `chat_id` with `python manage.py chat-id`. |
| "Couldn't reach Telegram" | Check the internet connection; some school or office Wi-Fi blocks Telegram. |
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
| `predict` or `train` says "2026 is the final exam" | That's on purpose: nothing reads 2026 until the one-time final exam in Phase 5. |
| `promote` says the model is frozen | The paper test is running (`paper_test.start_date` in the settings). The Brief keeps the model fixed until it ends. |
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

### Logs

Each command writes plain-English lines to the screen and to `logs/<Manila date>.log`, for example `logs/2027-04-01.log`, with Manila times. Failures are logged too, so you can see later what went wrong in a scheduled job.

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
2. 2026 stays locked: `python manage.py predict --date 2026-07-04` must refuse with "2026 is the final exam".
3. Open `reports/model_report_<version>.md` and check one number by hand: in "Log loss by season", the counted-seasons row is the average over 2019 and 2021–2025 weighted by games.

---

## Data credits

- The information used here was obtained free of charge from and is copyrighted by Retrosheet. Interested parties may contact Retrosheet at www.retrosheet.org.
- Player IDs come from the [Chadwick Baseball Bureau](https://github.com/chadwickbureau/register) register, used under the Open Data Commons Attribution License.
- Game IDs, schedules, teams, ballparks and this season's box scores come from the MLB Stats API, for individual, non-commercial use under [MLB Advanced Media's notice](http://gdx.mlb.com/components/copyright.txt).
- A few ballpark elevations in `data/static/parks.csv` were read from the [AWS Terrain Tiles](https://registry.opendata.aws/terrain-tiles/) (Mapzen), which combine public elevation data such as the USGS's.
- [Weather data by Open-Meteo.com](https://open-meteo.com/), under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), used within its free non-commercial terms (under 10,000 calls a day).
- 2025 odds: "MLB 2025 Closing Odds and Run Line Results" by minmaxxxer on [Hugging Face](https://huggingface.co/datasets/minmaxxxer/mlb-closing-odds-2025), under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). We store its moneyline and totals as rows of our own table.
- Live and past reference odds come from [The Odds API](https://the-odds-api.com/), whose terms let us store its data for personal use.
