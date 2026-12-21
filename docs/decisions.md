# Decisions

Every choice that shapes Project PS5, with the day it was made and why. Add a new row at the bottom of the table; never edit or delete an old one. If a later decision replaces an earlier one, say so in the new row.

A success-criteria bar in the Brief changes only with a dated row here, written before seeing the results it affects. Phase 1 adds a summary of each data source's terms below the table.

How to add a row:

- **Date:** the Manila date, as YYYY-MM-DD.
- **Decision:** what we chose, in one or two sentences, naming the setting or file when there is one.
- **Why:** the reason, and what we gave up if it matters.

| Date | Decision | Why |
|---|---|---|
| 2026-12-21 | Phase 0 was built by Claude in a cloud session for Myyo, on the branch `claude/project-thread-copzuw`, and arrives as a pull request instead of commits straight to `main`. | Myyo wanted to start the same day. The checks that need the laptop (doctor all green, Hello on the phone, /phase and /wrap-up) happen there after the merge. |
| 2026-12-21 | `job_runs` names its time columns `started_at` and `ended_at` instead of start and end, and adds `for_date` and `host`. | END is a reserved word in SQL. `for_date` ties a run to the US date it worked on, which `--date` replays need, and `host` shows which laptop ran it. |
| 2026-12-21 | Any setting or secret can be overridden by an environment variable named `PS5_` plus its section and key in capitals, such as `PS5_MONEY_MIN_EDGE` or `PS5_TELEGRAM_BOT_TOKEN`. The value keeps the setting's type, and doctor warns about a `PS5_` variable that matches no setting. | GitHub Actions passes settings and secrets this way in version 2. A typo in a variable name should be noticed, not silently ignored. |
| 2026-12-21 | A secret that still starts with `PASTE-` counts as missing. Secret values are replaced with `***` in logs, error messages and `job_runs`, and doctor only says whether each one is present. | Copying the example file is the first setup step, so a leftover placeholder should give the friendly "missing" message, not a confusing Telegram error. Logs get pasted into chats, so they must never hold a token. |
| 2026-12-21 | `manage.py` restarts itself with the project's `.venv` Python when it's started with another Python. `PS5_NO_VENV_SWITCH=1` turns this off. | Forgetting to activate the virtual environment is the most common beginner mistake, and this makes `python manage.py doctor` work either way. |
| 2026-12-21 | `requirements.txt` pins every package to an exact version, including the packages those packages need. | Both laptops, and the cloud later, get identical installs, and doctor can check each version. |
| 2026-12-21 | SQLite keeps its default journal mode, with foreign keys on and a 10-second wait when another job is writing. | The faster WAL mode adds two side files next to each database, which makes copying a database between laptops or to the cloud easy to get wrong. |
| 2026-12-21 | Times are stored in UTC, and the code refuses a time without a time zone. Log files are named by the Manila date. | The Brief says store UTC and show Manila. A file per Manila day matches when we read the logs. |
| 2026-12-21 | The prediction moment is a fixed rule in `src/timeutil.py`, not a setting: 07:00 UTC on the game's US baseball date, which is the date at the ballpark (US Eastern when the ballpark isn't known). | It's the Prediction contract, which training, backtests and live picks must all share, so editing a settings file shouldn't be able to change it. |
| 2026-12-21 | "The reference price made 3% worse" means the reference decimal odds × (1 − 0.03), so 1.95 becomes 1.89. Setting `money.reference_odds_worse_by`. | It's the stricter of the two readings (cutting only the profit part would give 1.92), which suits the strict go-live bar. |
| 2026-12-21 | The blend settings start market-only: intercept 0, market weight 1, model weight 0. | Until Phase 5 fits the real weights, the blended chance is the market's own chance, so picks can't come from an unfitted model. |
| 2026-12-21 | The odds budget of 400 credits a month is a setting from the start (`odds_api.monthly_credit_budget`). | Phase 6 must stop before the free plan's 500 credits run out, and every phase should use the same number. |
| 2026-12-21 | Doctor checks Telegram with getMe and getChat, which send nothing. It also has a Packages line, and warns when the project folder is inside OneDrive. | Doctor can run any time without messaging the phone. Missing packages are the most common setup failure, and OneDrive syncing can lock or damage the database files. |
| 2026-12-21 | Added `python manage.py chat-id`, which lists the chats that recently messaged the bot without marking anything as read. | The phase asks how to find the chat ID, and this uses our own bot instead of a stranger's bot. |
| 2026-12-21 | Telegram messages longer than 4,000 characters are split between lines. | Telegram refuses messages over 4,096 characters, and a busy day's picks with reasons could pass that. |
| 2026-12-21 | Tests block the internet and use fake secrets in a temporary folder, never `config/secrets.toml`. | The Brief says tests use only saved samples and fakes. Blocking the network turns an accidental real call into a clear test failure. |
| 2026-12-21 | The daily parlay moved into version 1, as Myyo decided in the master prompt: at most one a day, only on days with 2 or more strong picks from different games, priced at the legs' odds multiplied, with a 1% stake inside the 6% daily cap, tracked separately. Settings `[money.parlay]`, with `min_legs = 2`. | Phase 5 builds it, and the settings exist now so every phase uses the same numbers. |
| 2026-12-21 | The Week 0 email to ArenaPlus is gone from the plan. Nothing in the code or docs contacts a sportsbook. | Myyo's decision in the master prompt. The before-you-bet list now says to read the book's terms on who may play. |
| 2026-12-21 | `.gitignore` uses `/data/` and `/logs/`, which mean the top-level folders only. | A plain `data/` also matched `src/data/`, so Phase 1's data-source code would never have reached GitHub. `tests/test_repo_files.py` guards this. |
| 2026-12-21 | `.gitattributes` keeps text files with LF line endings in the repo. | Two Windows laptops and Linux cloud runners would otherwise flip line endings and make every file look changed. |
| 2026-12-21 | Game history comes from Retrosheet's per-season CSV files (`2015csvs.zip` to `2026csvs.zip`): game info, team stats, batting, pitching and players. | They're the easiest complete option: every game's line score, starting lineups and every player's batting and pitching line, as plain CSV that Python reads without extra tools. The game logs have no player lines, and the event files need the Chadwick command-line tools. |
| 2026-12-21 | Inside our database, a player is known by his MLB ID (the one Statcast uses), a team by its MLB team ID and a ballpark by its MLB venue ID. A game's ID has Retrosheet's form, home team code + date + game number, like `NYA202404010`, and MLB's gamePk sits beside it. | MLB IDs work for this season's live games on day one, while Retrosheet IDs only exist after their yearly release. MLB's games get the same game ID Retrosheet will give them, so history and live data share one format. |

## Data sources and their terms

Checked on 2026-12-21. Terms change, so check them again before relying on a source in a new way.

| Source | What we use it for | Terms in short | What we do about it |
|---|---|---|---|
| [Retrosheet](https://www.retrosheet.org/downloads/csvdownloads.html) | Every game from 2015 to 2026: line scores, lineups, starters, batting and pitching lines | Free for any use, as long as every copy or product built from it prominently shows Retrosheet's notice ([notice.txt](https://www.retrosheet.org/notice.txt)). No guarantee that the data is accurate, and it can be corrected later. | The notice is in the README's Data credits, and goes on the dashboard in version 2. Each season's file is downloaded once into `data/raw/retrosheet/`. Our checks look for errors, and a newer Retrosheet release can be loaded with `--redo`. |
| [MLB Stats API](https://statsapi.mlb.com) | Official game IDs (gamePk), first-pitch times, teams, ballparks, and this season's box scores | MLB Advanced Media's [notice](http://gdx.mlb.com/components/copyright.txt): "Only individual, non-commercial, non-bulk use of the Materials is permitted." | Personal use only. A pause between calls (setting `mlb_api.pause_seconds`), and a disk cache in `data/raw/mlb/`, so the same question is never asked twice. History asks for one schedule per season, not every box score. |
| [Chadwick Bureau register](https://github.com/chadwickbureau/register) | Linking Retrosheet, MLB (Statcast), Baseball-Reference and FanGraphs player IDs | Open Data Commons Attribution License 1.0: free to use and share with credit to the Chadwick Bureau. | Credit in the README. The 16 people files are downloaded once into `data/raw/chadwick/`. |

