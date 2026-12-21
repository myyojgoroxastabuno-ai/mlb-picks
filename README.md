# Project PS5

Project PS5 is our personal MLB picks assistant. Each day at 3 PM Manila it will look at the day's games, compare a machine-learning model with the betting market, and send at most 3 strong picks to my Telegram. It only suggests: it never places bets, logs in to betting sites or moves money. It runs on paper (no real money) until the go-live gate passes.

- The rules for the whole project are in [AGENTS.md](AGENTS.md), the Project Brief.
- Where the build stands is in [PROGRESS.md](PROGRESS.md), and the work diary is [LOG.md](LOG.md).
- Each phase's instructions are in [phases/](phases/), and the full plan is [docs/master-prompt.md](docs/master-prompt.md).

**Status:** Phase 0 (setup and foundations) is built. Next are its laptop checks (see Done when in [PROGRESS.md](PROGRESS.md)), then Phase 1, game history.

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

Tests mirror the code: `src/config.py` is tested by `tests/test_config.py`, `src/bot/send.py` by `tests/test_bot_send.py`, and so on. Saved sample data for tests goes in `tests/samples/`.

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

### Logs

Each command writes plain-English lines to the screen and to `logs/<Manila date>.log`, for example `logs/2027-04-01.log`, with Manila times. Failures are logged too, so you can see later what went wrong in a scheduled job.

### Tests

`python manage.py test` runs pytest. Two rules hold for every test (see `tests/conftest.py`): any internet connection fails loudly, and each test gets its own throwaway project folder with fake secrets, so it never touches your real settings, secrets, databases or Telegram.

### `manage.py` and the virtual environment

If a `.venv` folder exists and `manage.py` was started by another Python, it re-runs itself with `.venv`'s Python, so nobody has to activate anything. Set `PS5_NO_VENV_SWITCH=1` to turn that off. Expected problems (a missing secret, Telegram refusing) end with a short plain message; anything unexpected prints the full details and asks you to paste them into Claude.

### Partner checks for Phase 0

1. On github.com, `config/secrets.toml` doesn't exist, and `.gitignore` lists `config/secrets.toml`, `/data/` and `/logs/` (the leading `/` means the top-level folders, so our code in `src/data/` is still committed). `tests/test_repo_files.py` checks the same with git.
2. An environment variable really overrides a setting: in PowerShell, `$env:PS5_MONEY_MIN_EDGE = "0.04"`, then `python manage.py doctor` says "1 overridden by environment variables" (and `tests/test_config.py` covers it). Close the window afterwards.
3. On your own laptop, clone the repo and follow this README until `python manage.py doctor` is all green.

---

## Data credits

- The information used here was obtained free of charge from and is copyrighted by Retrosheet. Interested parties may contact Retrosheet at www.retrosheet.org.
- Player IDs come from the [Chadwick Baseball Bureau](https://github.com/chadwickbureau/register) register, used under the Open Data Commons Attribution License.
- Game IDs, schedules, teams, ballparks and this season's box scores come from the MLB Stats API, for individual, non-commercial use under [MLB Advanced Media's notice](http://gdx.mlb.com/components/copyright.txt).
- Phase 2 adds the Open-Meteo credit here.
