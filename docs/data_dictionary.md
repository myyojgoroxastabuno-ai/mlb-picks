# Data dictionary

Every table and column in Project PS5's two databases, in plain words. Each phase adds the tables it creates, in the same shape as `job_runs` below. A `--date` replay (Phase 6) writes the same live tables into `data/replay.db`. Every model feature is in the Features list at the end.

- `data/mlb.db`: history. Past seasons' games, players and ballparks (Phase 1), day-ahead weather and past odds (Phase 2), and the features built from them (Phase 3).
- `data/live.db`: this season. Games, picks, leans, bets, odds and job runs. It stays under 50 MB (setting `paths.live_db_max_mb`) so it can move to the cloud in version 2.

Rules for every table:

- Times are stored in UTC, in columns ending in `_at`. The code refuses a time without a time zone, so a local time can't sneak in. Messages and the dashboard show Manila time.
- A game's date is its US baseball date: the date at the ballpark (US Eastern when the ballpark isn't known). Columns holding it are named `us_date` or `for_date`.
- Money is in PHP. Odds are decimal odds, like 1.95.
- Chances are between 0 and 1, so 0.53 means 53%.

## How to add a table

Copy this block, fill it in, and keep the columns in the same order as the code.

```
### table_name (mlb.db or live.db, Phase N)

One row is: ...
Filled by: the job or file that writes it.
Key: the column or columns that make a row unique.

| Column | Type | Meaning | Example |
|---|---|---|---|
```

## live.db

### job_runs (live.db, Phase 0)

One row is: one run of a `manage.py` command or a scheduled job, such as `hello` now or `daily` from Phase 6.
Filled by: `src/db.py`, through `job_run(...)`, which every job uses.
Key: `id`.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `id` | whole number | Row number, given by the database. | `42` |
| `job` | text, up to 40 characters | Which command or job ran. | `hello` |
| `for_date` | date, may be empty | The US baseball date the job worked on, for jobs that work on one day; with `--date`, the day being replayed. | `2026-06-15` |
| `started_at` | date and time, UTC | When the run started. | `2026-12-21 07:00:03` |
| `ended_at` | date and time, UTC, may be empty | When it ended. Empty while it's still running. A row stuck on `running` with no `ended_at` means the run was killed, for example the window was closed or the laptop slept. | `2026-12-21 07:00:04` |
| `status` | text | `running`, `ok` or `failed`. Stopping a run with Ctrl+C counts as `failed`, with the message "Stopped by hand (Ctrl+C)". | `ok` |
| `message` | text, up to 2,000 characters, may be empty | A one-line summary when it went well, or the error when it failed. Secrets are replaced with `***` before saving. | `Sent the hello message` |
| `host` | text, up to 80 characters | The computer that ran it, so we can tell the two laptops (and the cloud, later) apart. | `MYYO-LAPTOP` |

### incidents (live.db, Phase 2)

One row is: one time a data source broke or sent strange data, from the moment a check found it until a later check found it working.
Filled by: `src/data/health.py`, through `python manage.py health` (and the daily job's checks from Phase 6).
Key: `id`. A source has at most one open row (empty `closed_at`) at a time.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `id` | whole number | Row number, given by the database. | `7` |
| `source` | text, up to 20 characters | Which source: `mlb`, `weather`, `odds`, `history`, `live` or `telegram`. | `weather` |
| `severity` | text | `fail`: picks that need the source are off while the row is open. `warn`: an alert only, like The Odds API's credits running low. | `fail` |
| `blocks` | text, may be empty | The markets the open row turns off, joined with commas: `moneyline,total` for MLB, The Odds API and the history, `total` for the weather, empty for the others. | `total` |
| `opened_at` | date and time, UTC | When a check first found the problem. | `2027-04-03 07:00:05` |
| `closed_at` | date and time, UTC, may be empty | When a check found it working again. Empty while it's still broken. | `2027-04-03 08:00:04` |
| `detail` | text | What broke, in plain words, as the alert said it. | `it didn't answer: HTTP 503` |

### predictions (live.db, Phase 4)

One row is: one model's chance for one game, as it was made.
Filled by: `src/model/predict.py` (`log_predictions`), from Phase 6's daily job at 3 PM Manila.
Key: `id`. One row per game, market, model version and kind; a repeat run keeps the first record.
After the paper test, a challenger model must beat these logged 3 PM chances on the latest 1,000 finished games before `python manage.py promote` accepts it.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `id` | whole number | Row number, given by the database. | `1204` |
| `game_id` | text, 12 characters | Our game ID. | `NYA202704010` |
| `us_date` | date | The game's US date. | `2027-04-01` |
| `market` | text | `moneyline` (totals come later). | `moneyline` |
| `model_version` | text | The saved model that made it, as in `models/registry.json`. | `ml-20261221-1` |
| `home_chance` | decimal | The home team's chance to win, after calibration. | `0.5612` |
| `kind` | text | `3pm` for the daily run, `replay` for a `--date` rerun. | `3pm` |
| `made_at` | date and time, UTC | When it was made. | `2027-04-01 07:00:12` |
| `reasons` | text (JSON), may be empty | The 2 or 3 reasons for each side: `{"home": [...], "away": [...]}`. | `{"home": ["Elo gives the home team a 57% chance", ...]}` |

### leans (live.db, Phase 5)

One row is: one shadow lean, the side of one game and market that the model likes at least 1 point more than the market's no-vig chance at 3 PM. Leans are never sent as picks; their CLV feeds go-live bar (a).
Filled by: `src/betting/leans.py` (`log_leans` at 3 PM from Phase 6's daily job; `close_leans` from the results job). Backtests never write here.
Key: `id`. At most one row per game and market; a repeat run keeps the first record.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `id` | whole number | Row number, given by the database. | `311` |
| `game_id` | text, 12 characters | Our game ID. | `NYA202704010` |
| `us_date` | date | The game's US date. | `2027-04-01` |
| `market` | text | `moneyline` (totals come later). | `moneyline` |
| `side` | text | `home` or `away` (`over` or `under` for totals). | `home` |
| `model_version` | text | The saved model that made the chance. | `ml-20261221-1` |
| `model_chance` | decimal | The model's own chance for this side (not the blend's). | `0.5612` |
| `market_3pm` | decimal | The market's no-vig chance for this side at 3 PM Manila. | `0.5233` |
| `market_close` | decimal, may be empty | The market's no-vig chance for this side at the close, once known. | `0.5371` |
| `clv` | decimal, may be empty | Closing line value: `market_close` minus `market_3pm`. Above 0 means the market moved toward the model. | `0.0138` |
| `made_at` | date and time, UTC | When the lean was logged. | `2027-04-01 07:00:12` |
| `closed_at` | date and time, UTC, may be empty | When the closing chance was added. | `2027-04-02 06:00:40` |

### games (live.db, Phase 6)

One row is: one game of a US date the jobs looked at, as MLB lists it now. A `--date` replay keeps the same tables in `data/replay.db`.
Filled by: `src/data/starters_live.py` (`save_slate`), from the daily, update, closing and results jobs.
Key: `game_id`.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `game_id` | text, 12 characters | Our game ID: home team's code, US date, game number. A rained-out game keeps the ID it had on the day it was listed. | `NYA202704010` |
| `game_pk` | whole number | MLB's game ID. A make-up game keeps it. | `777290` |
| `season` | whole number | The season. | `2027` |
| `us_date` | date | The US baseball date the game is listed on. | `2027-04-01` |
| `game_number` | whole number | 0 for a single game; 1 or 2 in a doubleheader. | `0` |
| `game_type` | text, 1 character | `R` regular season; `F`, `D`, `L` or `W` for the postseason rounds. | `R` |
| `away_team_id`, `home_team_id` | whole number | MLB's team IDs. Home is the team whose ballpark it is. | `111`, `147` |
| `venue_id` | whole number, may be empty | MLB's ballpark ID. | `3313` |
| `neutral_site` | yes/no | Away from the home team's home parks, from the season's schedule. | `no` |
| `first_pitch_utc` | date and time, UTC, may be empty | The scheduled first pitch. | `2027-04-01 23:05:00` |
| `time_tbd` | yes/no | No set start time yet, like a doubleheader's game 2. | `no` |
| `day_night` | text, may be empty | `day` or `night`, as MLB says. | `night` |
| `scheduled_innings` | whole number | Usually 9. | `9` |
| `state` | text | `scheduled`, `live`, `final`, `postponed`, `cancelled` or `suspended`. | `scheduled` |
| `status` | text, up to 40 characters | MLB's own words. | `Pre-Game` |
| `away_probable_id`, `home_probable_id` | whole number, may be empty | The announced starting pitchers' MLB IDs. Empty while still to be decided (TBD). | `543037` |
| `away_probable_name`, `home_probable_name` | text, may be empty | Their names. | `Gerrit Cole` |
| `away_score`, `home_score` | whole number, may be empty | The score, once known. | `3`, `5` |
| `innings` | whole number, may be empty | Innings played, once final. A game cut short voids totals bets. | `9` |
| `first_seen_at` | date and time, UTC | When a job first saw the game. | `2027-04-01 07:00:04` |
| `updated_at` | date and time, UTC | The last time its listing changed. | `2027-04-01 13:00:06` |

### forecasts (live.db, Phase 6)

One row is: the day-ahead weather forecast for one game's first pitch, as the daily job used it.
Filled by: `src/data/weather_forecast.py`, from the daily job.
Key: `game_id`.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `game_id` | text, 12 characters | Our game ID. | `BOS202704010` |
| `us_date` | date | The game's US date. | `2027-04-01` |
| `venue_id` | whole number, may be empty | MLB's ballpark ID. | `3` |
| `roof` | text | `open`, `closed` (a dome) or `unknown` (a retractable roof). | `open` |
| `forecast_for_utc` | date and time, UTC | First pitch, to the nearest hour. | `2027-04-01 23:00:00` |
| `lead_hours` | whole number, may be empty | 24: made a day before that hour. Empty for a dome. | `24` |
| `temperature_c` | decimal, may be empty | Temperature in °C. | `11.4` |
| `humidity_pct` | decimal, may be empty | Humidity in %. | `62` |
| `wind_kmh` | decimal, may be empty | Wind speed in km/h. | `18.0` |
| `wind_from_deg` | decimal, may be empty | The direction the wind blows from, in degrees. | `225` |
| `wind_out_kmh` | decimal, may be empty | The part blowing out toward center field. Below 0 blows in. | `17.9` |
| `precip_mm` | decimal, may be empty | Rain over the game's first 3 hours, in mm. | `0.4` |
| `source` | text | `open-meteo`, `dome` or `stored` (a replay). | `open-meteo` |
| `fetched_at` | date and time, UTC | When it was read. | `2027-04-01 07:00:09` |

### odds_calls (live.db, Phase 6)

One row is: one odds snapshot, meaning one call to The Odds API (in a replay, the stored odds).
Filled by: `src/data/odds_live.py`, from the daily job (3 PM), the closing job (waves) and the update job (re-checks).
Key: `id`. The odds budget adds up `cost` for the calendar month.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `id` | whole number | Row number, given by the database. | `57` |
| `us_date` | date | The US date it's for. | `2027-04-01` |
| `kind` | text | `3pm`, `closing` or `recheck`. | `closing` |
| `wave` | whole number, may be empty | The closing wave's number. | `2` |
| `event_id` | text, may be empty | A re-check's single game, in The Odds API's terms. | `e912...` |
| `taken_at` | date and time, UTC | When the snapshot was taken. | `2027-04-01 23:00:02` |
| `source` | text | `odds_api`, or `stored` in a replay. | `odds_api` |
| `cost` | whole number | Credits it cost (The Odds API's `x-requests-last`). | `2` |
| `used`, `remaining` | whole number, may be empty | The plan's credits used and left after it. | `96`, `404` |
| `games` | whole number | Our games it priced. | `5` |
| `file` | text, may be empty | The saved reply, under `data/raw/`. | `data/raw/odds_api/live/2027-04-01/closing-2.json` |
| `note` | text, may be empty | Anything worth knowing, like games it found no odds for. | |

### odds_quotes (live.db, Phase 6)

One row is: one game and market in one snapshot: the median bookmaker's prices and the market's no-vig chance.
Filled by: `src/data/odds_live.py`, with each `odds_calls` row.
Key: `id`. One row per call, game and market.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `id` | whole number | Row number, given by the database. | `802` |
| `call_id` | whole number | The `odds_calls` row it belongs to. | `57` |
| `game_id` | text, 12 characters | Our game ID. | `NYA202704010` |
| `market` | text | `moneyline` or `total`. | `moneyline` |
| `line` | decimal, may be empty | A total's runs line. | `8.5` |
| `home_price`, `away_price` | decimal odds, may be empty | The median book's price for home and away (totals: over and under). | `1.83`, `2.05` |
| `home_chance` | decimal, may be empty | The median of each book's no-vig chance for home (totals: over). | `0.5412` |
| `books` | whole number | How many books priced it. | `9` |
| `pinnacle_home`, `pinnacle_away` | decimal odds, may be empty | Pinnacle's own prices, kept for comparison. | `1.85`, `2.06` |

### days (live.db, Phase 6)

One row is: what the daily job decided for one US date. A second run finds this row and changes nothing.
Filled by: `src/pipeline/daily.py`.
Key: `us_date`.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `us_date` | date | The US date. | `2027-04-01` |
| `made_at` | date and time, UTC | When the picks were made. | `2027-04-01 07:00:15` |
| `status` | text | `picks`, `no_picks`, `no_games`, `paused` or `blocked` (bad or missing data; tried again on the next run). | `picks` |
| `model_version` | text, may be empty | The model that made the chances. | `ml-20261221-1` |
| `games` | whole number | The date's games. | `15` |
| `predicted` | whole number | Games with a model chance. | `14` |
| `picks`, `price_checks`, `leans` | whole number | How many of each. | `2`, `3`, `11` |
| `parlay` | yes/no | Whether there's a parlay. | `yes` |
| `on_time` | yes/no | Made by 3:30 PM Manila (go-live bar 4d). | `yes` |
| `note` | text, may be empty | Why there are no picks, and the games left out. | `the home starter isn't announced yet` |

### picks (live.db, Phase 6)

One row is: one strong pick or price check as made at 3 PM, with what happened to it later.
Filled by: `src/pipeline/daily.py` at 3 PM; `update.py`, `book_price.py` and `results.py` change it later.
Key: `id`. One row per US date, game, market and side.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `id` | whole number | Row number, given by the database. | `31` |
| `us_date` | date | The game's US date. | `2027-04-01` |
| `number` | whole number | The number shown that day: picks first, then price checks. `python manage.py odds 3 1.95` uses it. | `3` |
| `kind` | text | `pick` or `price_check`. A price check my book's price made strong becomes `pick`. | `pick` |
| `game_id` | text, 12 characters | Our game ID. | `TOR202507010` |
| `market` | text | `moneyline` (totals come later). | `moneyline` |
| `side` | text | `home` or `away` (`over` or `under` for totals). | `home` |
| `line` | decimal, may be empty | A total's line. | |
| `label` | text, up to 80 characters | The pick in words; a doubleheader adds the game. | `Toronto Blue Jays to win vs New York Yankees` |
| `model_version` | text | The model that made the chance. | `ml-20261221-1` |
| `model_chance` | decimal | The model's chance for this side. | `0.494` |
| `market_chance` | decimal | The market's no-vig chance at 3 PM. | `0.402` |
| `chance` | decimal | The blended chance. A starter change can update it. | `0.448` |
| `reference_price` | decimal odds | The median book's price at 3 PM. | `2.49` |
| `worse_by` | decimal | How much worse the reference is made until my book's price comes (0.03). | `0.03` |
| `book_price` | decimal odds, may be empty | My book's price, once typed in. | `2.40` |
| `price` | decimal odds | The price it's judged at: my book's, else the reference made 3% worse. | `2.4153` |
| `edge` | decimal | `chance` × `price` − 1. | `0.0821` |
| `min_odds` | decimal odds | The lowest odds worth taking, as shown (rounded up). | `2.30` |
| `stake` | whole number | PHP. 0 for a price check. | `100` |
| `first_pitch_utc` | date and time, UTC, may be empty | First pitch. | `2025-07-01 19:07:00` |
| `away_starter_id`, `home_starter_id` | whole number, may be empty | The probable starters it was made with. | `543037` |
| `reasons` | text (JSON), may be empty | 2 or 3 plain sentences. | `["Toronto Blue Jays' run difference is +0.41 a game over its last 30 ..."]` |
| `state` | text | `open`, `still_good`, `changed`, `cancelled` (graded void) or `dropped` (my book's price is too low, so it isn't graded). | `open` |
| `state_note` | text, may be empty | Why the state changed, in plain words. | `home starter: 502 → New Guy` |
| `made_at` | date and time, UTC | When it was made. | `2027-04-01 07:00:15` |
| `promoted_at` | date and time, UTC, may be empty | When my book's price made a price check strong. | |
| `updated_at` | date and time, UTC, may be empty | The last change. | |
| `outcome` | text, may be empty | `win`, `loss`, `push` or `void`, once graded. | `win` |
| `profit` | decimal, may be empty | PHP. 0 for a price check, which has no stake. | `141.53` |
| `close_chance` | decimal, may be empty | The market's no-vig chance at the close. | `0.3893` |
| `clv` | decimal, may be empty | `price` × `close_chance` − 1. | `-0.0597` |
| `settled_at` | date and time, UTC, may be empty | When it was graded. | `2027-04-02 06:00:30` |

### parlays (live.db, Phase 6)

One row is: the day's parlay of strong picks from different games, tracked apart from the singles.
Filled by: `src/pipeline/daily.py`; graded by `results.py`.
Key: `id`. At most one row per US date.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `id` | whole number | Row number, given by the database. | `4` |
| `us_date` | date | The US date. | `2027-04-01` |
| `legs` | text (JSON) | The `picks` row IDs of its legs. | `[31, 32]` |
| `price` | decimal odds | The legs' prices multiplied. | `5.21` |
| `chance` | decimal | The legs' chances multiplied. | `0.2142` |
| `edge` | decimal | `chance` × `price` − 1. | `0.116` |
| `stake` | whole number | PHP. | `100` |
| `made_at` | date and time, UTC | When it was made. | `2027-04-01 07:00:15` |
| `outcome` | text, may be empty | `win`, `loss` or `void`. A void leg drops out and the rest stand; a lost leg settles it at once. | `win` |
| `profit` | decimal, may be empty | PHP. | `421.00` |
| `settled_at` | date and time, UTC, may be empty | When it was graded. | |
| `note` | text, may be empty | Legs that dropped out. | |

### pick_updates (live.db, Phase 6)

One row is: one change to a pick after 3 PM: a new starter, a postponement or cancellation, or my book's price. A moved start time is only reported.
Filled by: `src/pipeline/update.py` and `book_price.py`.
Key: `id`.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `id` | whole number | Row number, given by the database. | `9` |
| `pick_id` | whole number | The `picks` row. | `31` |
| `at` | date and time, UTC | When it changed. | `2027-04-01 14:00:05` |
| `reason` | text | `starter`, `postponed`, `cancelled` or `price`. | `starter` |
| `state` | text | The pick's state after it. | `still_good` |
| `detail` | text | What changed, in plain words. | `home starter: Cole → Schmidt. Model 56% → 53% ...` |
| `chance`, `edge` | decimal, may be empty | The new blended chance and edge, when re-checked. | `0.53`, `0.041` |

### book_prices (live.db, Phase 6)

One row is: one price I typed in from my book for a pick or price check, kept to measure its CLV (go-live bar 4b).
Filled by: `src/pipeline/book_price.py` (`python manage.py odds`); its CLV by `results.py`.
Key: `id`. The gate counts each pick once, at the last price logged before first pitch.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `id` | whole number | Row number, given by the database. | `12` |
| `pick_id` | whole number | The `picks` row. | `33` |
| `us_date` | date | The game's US date. | `2027-04-01` |
| `game_id` | text, 12 characters | Our game ID. | `COL202507010` |
| `market`, `side` | text | As in `picks`. | `moneyline`, `home` |
| `price` | decimal odds | My book's price. | `2.55` |
| `logged_at` | date and time, UTC | When I typed it in. | `2027-04-01 08:12:40` |
| `edge` | decimal | The edge at this price when it was typed in. | `0.048` |
| `promoted` | yes/no | It made a price check a strong pick. | `yes` |
| `close_chance` | decimal, may be empty | The market's no-vig chance for this side at the close. | `0.405` |
| `clv` | decimal, may be empty | `price` × `close_chance` − 1. | `0.0328` |

### bets (live.db, Phase 7)

One row is: one thing I did with a pick or price check: a bet I placed (at my price and stake) or a skip.
Filled by: `src/pipeline/bet_log.py` (`python manage.py placed` and `skip`; Phase 7's `/placed` and `/skip`).
Key: `id`. A pick can have several bets; a skip can't follow a bet, and a bet after a skip replaces it.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `id` | whole number | Row number, given by the database. | `7` |
| `pick_id` | whole number | The `picks` row. | `33` |
| `us_date` | date | The game's US date. | `2027-04-01` |
| `action` | text | `placed` or `skipped`. | `placed` |
| `price` | decimal odds | My book's price, for a placed bet. Empty for a skip. | `2.35` |
| `stake` | whole number, PHP | My stake, for a placed bet. Empty for a skip. | `100` |
| `reason` | text | Why I skipped it. Empty for a bet. | `price too low` |
| `warnings` | text (JSON list) | The warnings the bet got when logged (below the minimum, and the overbetting warnings). Empty when none. | `["Warning: the suggested stake is 100 PHP and you bet 300. ..."]` |
| `logged_at` | date and time, UTC | When I logged it. | `2027-04-01 09:40:12` |

### notes (live.db, Phase 7)

One row is: one note I wrote on a pick or price check.
Filled by: `src/pipeline/bet_log.py` (`python manage.py note`; Phase 7's `/note`).
Key: `id`.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `id` | whole number | Row number, given by the database. | `3` |
| `pick_id` | whole number | The `picks` row. | `33` |
| `us_date` | date | The game's US date. | `2027-04-01` |
| `text` | text | The note, at most 500 characters. | `ArenaPlus only had 3.00` |
| `logged_at` | date and time, UTC | When I wrote it. | `2027-04-01 09:41:03` |

### snapshots (live.db, Phase 6)

One row is: exactly what a pick, price check or lean was made from, so it can be checked later.
Filled by: `src/pipeline/daily.py`.
Key: `id`. One row per US date, game and market.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `id` | whole number | Row number, given by the database. | `40` |
| `us_date` | date | The game's US date. | `2027-04-01` |
| `game_id` | text, 12 characters | Our game ID. | `NYA202704010` |
| `market` | text | `moneyline` (totals come later). | `moneyline` |
| `model_version` | text | The model. | `ml-20261221-1` |
| `feature_version` | text | The feature list's fingerprint (12 characters). | `3b1c09d2a4f1` |
| `made_at` | date and time, UTC | When it was made. | `2027-04-01 07:00:15` |
| `features` | text (JSON) | Every feature the model was given. | `{"elo_home_win_prob": 0.57, ...}` |
| `odds` | text (JSON) | The 3 PM quote it was priced from. | `{"home_price": 1.83, ...}` |
| `detail` | text (JSON) | Starters, weather, chances and the blend's weights. | `{"blend": {"intercept": 0.0, "market_weight": 0.836, ...}}` |

### risk_events (live.db, Phase 6)

One row is: something I did to the stop rules.
Filled by: `src/pipeline/ledger.py` (`add_event`); Phase 7's `/pause`, `/resume` and self-review commands.
Key: `id`.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `id` | whole number | Row number, given by the database. | `2` |
| `at` | date and time, UTC | When. | `2027-05-03 02:00:00` |
| `kind` | text | `restart` (after stop 1), `review_done` (after stop 2), `pause` or `resume`. | `review_done` |
| `note` | text, may be empty | Why, in my words. | `reviewed the 5 losses: bad luck, no bug` |

### closing_waves (live.db, Phase 6)

One row is: one of a day's closing-odds waves: when its snapshot is due, its games, and whether it was taken.
Filled by: `src/pipeline/closing.py`. Planned rows are made again at every run; taken, skipped and failed rows stay.
Key: `id`. One row per US date and wave number.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `id` | whole number | Row number, given by the database. | `18` |
| `us_date` | date | The US date. | `2027-04-01` |
| `number` | whole number | The wave's number, in start-time order. | `2` |
| `due_at` | date and time, UTC | 5 minutes before its first game. | `2027-04-01 22:30:00` |
| `first_pitch_utc`, `last_pitch_utc` | date and time, UTC | Its first and last game's start. | `2027-04-01 22:35:00` |
| `games` | text (JSON) | Its game IDs. | `["MIA202704010", "TBA202704010"]` |
| `status` | text | `planned`, `taken`, `skipped` (the budget said no) or `failed`. | `taken` |
| `call_id` | whole number, may be empty | The `odds_calls` row of its snapshot. | `57` |
| `done_at` | date and time, UTC, may be empty | When it was taken. | `2027-04-01 22:30:04` |
| `note` | text, may be empty | Like games it found no odds for. | `No odds for PHI202507010` |

### messages (live.db, Phase 7)

One row is: one Telegram message a job made, and whether it went out.
Filled by: `src/bot/outbox.py`, through `src/bot/notify.py` (the jobs' messages and the stop-rule and failed-job alerts), `src/pipeline/alerts.py` (the missed-run alert) and `src/data/health.py` (source alerts, through `outbox_sender`).
Key: `id`. `key` is unique, so a message is never sent twice.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `id` | whole number | Row number, given by the database. | `12` |
| `key` | text, up to 60 characters | What the message is about: `daily:<US date>` (`daily-blocked:<US date>` for a blocked day's "no picks" message, so a later successful run still sends its picks), `update:<first pick_updates id>`, `results:<US date>`, `weekly:<Monday>`, `alert:missed-daily:<US date>`, `alert:<job>-failed:<US date>`, `alert:stop:<drawdown or review>:<times cleared before>` (a stop rule alerts again only after I cleared it), or `alert:<UTC time>:<text fingerprint>` for a health check's alert. | `daily:2027-04-01` |
| `kind` | text, up to 12 characters | `daily`, `update`, `cancel`, `results`, `weekly` or `alert`. | `daily` |
| `us_date` | date, may be empty | The US date it's about. | `2027-04-01` |
| `text` | text | The message as made. A retry sends this same text, with a "Sent late" line on top. | `MLB for Thu 1 Apr (US date): 1 strong pick, 3 price checks ...` |
| `made_at` | date and time, UTC | When the job made it. | `2027-04-01 07:00:12` |
| `sent_at` | date and time, UTC, may be empty | When Telegram took it; empty until then. | `2027-04-01 07:00:13` |
| `error` | text, may be empty | Why the last try failed. A replay's message has no error and no `sent_at` until it's sent with `--send`. | `Couldn't reach Telegram (ConnectTimeout).` |

### alerts (live.db, Phase 6)

One row is: one alert that should go out once a day at most. Since Phase 7 every alert goes through the `messages` table above, which records whether it went out; this table keeps the days a stop rule held picks, and the missed-run alerts sent before Phase 7.
Filled by: `results.py` (`stop_rule`); `src/pipeline/alerts.py` wrote `missed_daily` rows before Phase 7.
Key: `id`. One row per kind and US date.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `id` | whole number | Row number, given by the database. | `1` |
| `kind` | text, up to 20 characters | `missed_daily` (the 3 PM picks weren't made by 3:30 PM) or `stop_rule` (a stop rule paused picks). | `missed_daily` |
| `us_date` | date | The US date it's about. | `2027-04-01` |
| `sent_at` | date and time, UTC | When it went out. | `2027-04-01 13:00:04` |
| `text` | text | The alert as sent. | `⚠️ PS5 alert: the 3 PM picks for US date Thu 01 Apr weren't made by 3:30 PM Manila ...` |

## mlb.db

Filled by `python manage.py backfill` (Phase 1) from Retrosheet, the MLB Stats API and the Chadwick register; the code for every table is in `src/data/tables.py`. MLB's box scores fill the same tables for this season's games, so nothing later needs to know where a game came from.

How things are named inside these tables:

- **A game** is known by a Retrosheet-style ID: the home team's Retrosheet code, the US date and the game number, like `NYA202404010` (0 for a single game, 1 or 2 in a doubleheader). MLB's own game ID (`game_pk`) sits beside it once the game is linked to MLB's schedule.
- **A player** is known by his MLB ID, the one Statcast uses, like `592450`. A player the Chadwick register doesn't link yet gets a temporary negative ID until a later backfill with `--redo`.
- **A team** is known by its MLB team ID, like `147` for the Yankees, which stays the same when a team moves or changes its name. **A ballpark** is known by its MLB venue ID, like `3313`.
- A count that a source doesn't give is empty, never 0.

### games (mlb.db, Phase 1)

One row is: one regular-season or postseason game that was played to the end. Spring training, exhibitions and All-Star games are left out. A postponed game appears once, on the day it was made up.
Filled by: `src/data/retrosheet.py` (or `src/data/mlb_api.py` for MLB's box scores), then `src/data/link.py`.
Key: `game_id`. No two games share `us_date`, `home_team_id` and `game_number`, and no two share a `game_pk`.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `game_id` | text, 12 characters | Our game ID: home team code + US date + game number. | `NYA202404010` |
| `game_pk` | whole number, may be empty | MLB's game ID. Empty until the game is linked to MLB's schedule. | `745444` |
| `season` | whole number | The season. | `2024` |
| `us_date` | date | The US baseball date the game began, the date at the ballpark. | `2024-04-01` |
| `completed_us_date` | date, may be empty | For a game suspended and finished on a later day, the day it finished. Its result is only known after this day, so features must wait for it. Empty for every other game. | `2024-04-02` |
| `game_number` | whole number | 0 for a single game; 1 or 2 for the games of a doubleheader. | `0` |
| `game_type` | one letter | `R` regular season (tiebreaker games count here), `F` wild card series, `D` division series, `L` league championship series, `W` World Series, `P` a postseason game whose round isn't known yet. | `R` |
| `away_team_id` | whole number | The visiting team's MLB team ID. | `111` |
| `home_team_id` | whole number | The home team's MLB team ID: the team whose ballpark it is, as Retrosheet records it, or the team listed as home at a neutral site. In a few games moved to the visitors' park, MLB calls the other team home because it still batted last; we don't (see `home_bats_first`). So match odds to games by team, not by which side is home. | `147` |
| `venue_id` | whole number, may be empty | The ballpark's MLB venue ID, from MLB's schedule. A suspended game finished in another park keeps the park where it began, as Retrosheet does. | `3313` |
| `retro_park_id` | text, may be empty | Retrosheet's code for the ballpark. | `NYC21` |
| `neutral_site` | yes/no, may be empty | Yes when the game wasn't at one of the home team's home parks that season, like a game in London or the 2020 postseason. A team's home parks are the one where it played the most home games and any with at least 10 (setting `data_checks.neutral_site_max_games`), so Toronto's 2021 games in Dunedin and Buffalo count as home games. | `no` |
| `first_pitch_utc` | date and time, UTC, may be empty | The scheduled first pitch, from MLB's schedule. For the second game of a doubleheader MLB sometimes lists an estimate. | `2024-04-01 23:05:00` |
| `day_night` | text, may be empty | `day` or `night`, as the source says. Retrosheet and MLB disagree on some suspended games and late-afternoon starts, so features should work it out from `first_pitch_utc` and the park's time zone instead. | `night` |
| `scheduled_innings` | whole number | 9, or 7 for doubleheader games in 2020 and 2021. Keep 7-inning games out of totals training. | `9` |
| `innings_played` | whole number, may be empty | The last inning either team batted in: more than scheduled means extra innings, fewer means the game ended early. | `9` |
| `uses_dh` | yes/no | Whether a designated hitter was used. | `yes` |
| `extra_runner_rule` | yes/no | Whether extra innings started with a runner on second base: regular-season games from 2020 on. | `yes` |
| `home_bats_first` | yes/no | Yes in the rare games where the home team batted first: a game moved to the visitors' park, where the visitors still batted last (36 games from 2015 to 2026, most of them in 2020). Retrosheet marks them with `htbf`, MLB with `reverseHomeAwayStatus`. | `no` |
| `away_runs`, `home_runs` | whole numbers | The final score. | `3`, `5` |
| `away_starter_id`, `home_starter_id` | whole numbers, may be empty | Each team's starting pitcher (MLB player ID). | `543037` |
| `source` | text | Where the game came from: `retrosheet` or `mlb`. | `retrosheet` |

### linescores (mlb.db, Phase 1)

One row is: the runs one team scored in one inning. An inning a team didn't bat in (the home team ahead after the top of the 9th) has no row.
Filled by: the same readers as `games`.
Key: `game_id`, `team_id`, `inning`.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `game_id` | text | The game. | `NYA202404010` |
| `team_id` | whole number | The batting team. | `147` |
| `inning` | whole number | 1 to 9, then 10 and up for extra innings. First-inning and first-five-innings bets use these. | `1` |
| `runs` | whole number | Runs scored in that inning. A team's innings add up to its final score; the checks make sure. | `2` |

### team_games (mlb.db, Phase 1)

One row is: one team's totals in one game, two rows per game.
Filled by: the same readers as `games`.
Key: `game_id`, `team_id`.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `game_id` | text | The game. | `NYA202404010` |
| `team_id` | whole number | The team. | `147` |
| `side` | text | `away` or `home`. | `home` |
| `opponent_id` | whole number | The other team. | `111` |
| `runs` | whole number | Runs the team scored. | `5` |
| `won` | yes/no, may be empty | Whether the team won; empty for a tie. | `yes` |
| `lob` | whole number, may be empty | Runners the team left on base. In extra innings MLB counts the automatic runner placed on second if he's left on base and Retrosheet doesn't, so the two sources can differ in those games. Not meant for features. | `6` |
| `errors` | whole number, may be empty | Errors the team's fielders made. | `1` |
| `double_plays` | whole number, may be empty | Double plays the team's fielders turned. Only Retrosheet gives it. | `1` |
| `b_pa`, `b_ab`, `b_h`, `b_doubles`, `b_triples`, `b_hr` | whole numbers, may be empty | Batting: plate appearances, at-bats, hits, doubles, triples, home runs. | `38`, `34`, `9`, `2`, `0`, `1` |
| `b_bb`, `b_ibb`, `b_hbp`, `b_k` | whole numbers, may be empty | Batting: walks (including intentional), intentional walks, hit by pitch, strikeouts. | `3`, `0`, `1`, `8` |
| `b_sb`, `b_cs`, `b_sh`, `b_sf`, `b_gdp` | whole numbers, may be empty | Stolen bases, caught stealing, sacrifice bunts, sacrifice flies, grounded into double plays. | `1`, `0`, `0`, `0`, `1` |
| `p_outs`, `p_bf` | whole numbers, may be empty | Pitching: outs recorded (27 for 9 innings) and batters faced. | `27`, `36` |
| `p_h`, `p_hr`, `p_r`, `p_er`, `p_bb`, `p_k`, `p_hbp` | whole numbers, may be empty | Pitching: hits, home runs, runs and earned runs allowed, walks, strikeouts, hit batters. | `7`, `1`, `3`, `3`, `2`, `9`, `0` |

### batting_lines (mlb.db, Phase 1)

One row is: one player's batting in one game, for everyone who had a spot in the batting order (pinch hitters, pinch runners and defensive replacements included). Pitchers who never came to bat have no row, although Retrosheet's file lists them.
Filled by: the same readers as `games`.
Key: `game_id`, `player_id`.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `game_id` | text | The game. | `NYA202404010` |
| `player_id` | whole number | The player's MLB ID. | `592450` |
| `team_id` | whole number | His team. | `147` |
| `retro_id` | text, may be empty | His Retrosheet ID; empty for MLB's games. | `judga001` |
| `lineup_pos` | whole number, may be empty | His spot in the batting order, 1 to 9. | `2` |
| `seq` | whole number, may be empty | 1 if he started in that spot, 2 for the first player to replace him there, and so on. | `1` |
| `is_dh`, `is_ph`, `is_pr` | yes/no | Whether he was the designated hitter, a pinch hitter, a pinch runner. | `no` |
| `pa`, `ab`, `r`, `h`, `doubles`, `triples`, `hr`, `rbi` | whole numbers, may be empty | Plate appearances, at-bats, runs, hits, doubles, triples, home runs, runs batted in. | `5`, `4`, `1`, `2`, `1`, `0`, `1`, `2` |
| `sh`, `sf`, `hbp`, `bb`, `ibb`, `k` | whole numbers, may be empty | Sacrifice bunts and flies, hit by pitch, walks (including intentional), intentional walks, strikeouts. | `0`, `0`, `0`, `1`, `0`, `1` |
| `sb`, `cs`, `gdp`, `xi` | whole numbers, may be empty | Stolen bases, caught stealing, grounded into double plays, reached on catcher's interference. | `0`, `0`, `0`, `0` |

### pitching_lines (mlb.db, Phase 1)

One row is: one pitcher's line in one game. A pitcher who left the mound and came back later has one row with both parts added up.
Filled by: the same readers as `games`.
Key: `game_id`, `player_id`.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `game_id` | text | The game. | `NYA202404010` |
| `player_id` | whole number | The pitcher's MLB ID. | `543037` |
| `team_id` | whole number | His team. | `147` |
| `retro_id` | text, may be empty | His Retrosheet ID; empty for MLB's games. | `coleg001` |
| `seq` | whole number | The order the team's pitchers appeared in: 1 is the starting pitcher. | `1` |
| `outs` | whole number, may be empty | Outs he recorded; 3 outs make an inning, so 19 outs is 6⅓ innings. | `19` |
| `bf` | whole number, may be empty | Batters he faced. | `26` |
| `h`, `doubles`, `triples`, `hr`, `r`, `er` | whole numbers, may be empty | Hits, doubles, triples, home runs, runs and earned runs he allowed. | `5`, `1`, `0`, `1`, `2`, `2` |
| `bb`, `ibb`, `k`, `hbp` | whole numbers, may be empty | Walks (including intentional), intentional walks, strikeouts, batters hit. | `2`, `0`, `8`, `0` |
| `wp`, `bk`, `sh`, `sf` | whole numbers, may be empty | Wild pitches, balks, sacrifice bunts and flies against him. | `0`, `0`, `0`, `1` |
| `win`, `loss`, `save` | yes/no | Whether he got the win, the loss or the save. | `yes`, `no`, `no` |

### lineups (mlb.db, Phase 1)

One row is: one spot in a team's starting lineup, nine per team per game.
Filled by: the same readers as `games`.
Key: `game_id`, `team_id`, `batting_order`.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `game_id` | text | The game. | `NYA202404010` |
| `team_id` | whole number | The team. | `147` |
| `batting_order` | whole number | 1 to 9. | `2` |
| `player_id` | whole number | The player who started in that spot. | `592450` |
| `position` | whole number, may be empty | Where he started in the field: 1 P, 2 C, 3 1B, 4 2B, 5 3B, 6 SS, 7 LF, 8 CF, 9 RF, 10 DH. A starting pitcher who is also the DH counts as DH. | `9` |

### players (mlb.db, Phase 1)

One row is: one player who appears in a stored game.
Filled by: the readers, through `save_players()`. A detail a source doesn't know keeps the value stored before.
Key: `player_id`. No two players share a `retro_id`.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `player_id` | whole number | MLB ID. Below 0 means a temporary ID until the Chadwick register links him (the data report lists these). | `592450` |
| `retro_id` | text, may be empty | Retrosheet ID. | `judga001` |
| `name_first`, `name_last` | text, may be empty | First and last name. | `Aaron`, `Judge` |
| `bats` | one letter, may be empty | `L`, `R` or `B` (both, a switch hitter). | `R` |
| `throws` | one letter, may be empty | `L` or `R` (`B` for the rare pitcher who throws with both). | `R` |

### teams (mlb.db, Phase 1)

One row is: one team in one season, with the code Retrosheet used for it that season.
Filled by: the backfill, from `data/static/teams.csv`.
Key: `season`, `team_id`.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `season` | whole number | The season. | `2024` |
| `team_id` | whole number | MLB team ID. | `147` |
| `retro_code` | text, 3 characters | Retrosheet's team code that season. | `NYA` |
| `name` | text | The team's name that season. | `New York Yankees` |
| `league` | text | `AL` or `NL`. | `AL` |

### venues (mlb.db, Phase 1)

One row is: one ballpark where a stored game was played. Parks are listed on their own, not per team, because teams move.
Filled by: `src/data/parks.py`, from MLB's venue list with `data/static/parks.csv` on top.
Key: `venue_id`.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `venue_id` | whole number | MLB venue ID. | `3` |
| `retro_park_id` | text, may be empty | Retrosheet's code for the park, the one most of its games carry. | `BOS07` |
| `name` | text | The park's name. | `Fenway Park` |
| `city`, `country` | text, may be empty | Where it is. | `Boston`, `USA` |
| `latitude`, `longitude` | decimal numbers, may be empty | Its location, for weather forecasts. | `42.346456`, `-71.097441` |
| `elevation_ft` | whole number, may be empty | Height above sea level, in feet. From MLB, or from `data/static/parks.csv` for the parks MLB leaves out (Mexico City's is 7,342). | `21` |
| `roof` | text, may be empty | `open`, `retractable` or `dome`. | `open` |
| `cf_bearing_deg` | decimal number, may be empty | Compass direction from home plate to center field: 0 north, 90 east. With the wind direction it tells whether the wind blows out or in. Empty for domes, which have no wind, and for most one-off sites, whose few games treat the wind as unknown. | `45.0` |
| `time_zone` | text, may be empty | The park's time zone. | `America/New_York` |
| `neutral` | yes/no | A one-off site: no team played 10 or more games there in any season (setting `data_checks.neutral_site_max_games`), unless `parks.csv` says otherwise. | `no` |
| `source` | text | Where its facts came from: `mlb`, `static` (parks.csv), both joined with `+`, or `games` when only the games mention it. | `mlb` |

### weather (mlb.db, Phase 2)

One row is: the day-ahead forecast for one game's first pitch, as it was known before the prediction moment (07:00 UTC on the game's US date).
Filled by: `src/data/weather.py`, through `python manage.py backfill-extra`, from Open-Meteo's Previous Runs API (one download per ballpark per season, kept in `data/raw/open_meteo/`).
Key: `game_id`. Only games from 2024 on have a row (setting `weather.first_season`): Open-Meteo's archive of past forecasts starts in January 2024. An earlier game has no row, which the model treats as missing, never as zeros.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `game_id` | text, 12 characters | Our game ID (see `games`). | `BOS202407010` |
| `venue_id` | whole number | The ballpark, MLB venue ID. | `3` |
| `roof` | text | `open`; `closed` for a dome; `unknown` for a retractable roof, because the team decides after the prediction moment. | `open` |
| `forecast_for_utc` | date and time, UTC | The hour the values describe: first pitch, rounded to the nearest hour. | `2024-07-01 23:00:00` |
| `lead_hours` | whole number, may be empty | How many hours before that hour the forecast was made: 24 (Open-Meteo's "day 1" values). Empty for domes. | `24` |
| `temperature_c` | decimal number, may be empty | Air temperature 2 m above the ground, °C. Domes: 22. | `24.6` |
| `humidity_pct` | decimal number, may be empty | Relative humidity, %. Domes: 50. | `68` |
| `wind_kmh` | decimal number, may be empty | Wind speed 10 m above the ground, km/h. Domes: 0. | `14.4` |
| `wind_from_deg` | decimal number, may be empty | Where the wind comes from: 0 north, 90 east. Empty for domes. | `225` |
| `wind_out_kmh` | decimal number, may be empty | The part of the wind blowing from home plate toward center field: below 0 means blowing in. Empty when the park's center-field direction isn't known (a few one-off sites). Domes: 0. | `14.4` |
| `precip_mm` | decimal number, may be empty | Rain forecast over the game's first 3 hours (setting `weather.game_hours`), mm. Open-Meteo's archive keeps no rain chance, so this is the amount. Domes: 0. | `0.4` |
| `source` | text | `open-meteo`, or `dome` for the neutral indoor values. | `open-meteo` |

### odds_history (mlb.db, Phase 2)

One row is: one past price for one side of one market of one game, from one book at one moment.
Filled by: `src/data/odds_history.py` (the free 2025 set) and `src/data/odds_api.py` (The Odds API's past odds, once the paid month is bought), through `python manage.py backfill-extra`.
Key: `id`. No two rows share `source`, `event_id`, `market`, `outcome`, `book` and `kind`.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `id` | whole number | Row number, given by the database. | `1201` |
| `source` | text, up to 20 characters | `free_2025` (the Hugging Face set) or `odds_api`. | `free_2025` |
| `event_id` | text, up to 40 characters | The source's own ID for the game. | `beYlsEi4` |
| `season` | whole number | The season. | `2025` |
| `us_date` | date | The game's date as the source gives it (US Eastern). | `2025-04-01` |
| `start_utc` | date and time, UTC, may be empty | First pitch as the source gives it. | `2025-04-01 23:05:00` |
| `home_team`, `away_team` | text, up to 40 characters | The source's team names, kept to check links by eye. | `New York Yankees`, `Boston Red Sox` |
| `game_id` | text, 12 characters, may be empty | Our game, once linked. Empty when it matched none (the backfill-extra report lists those). | `NYA202504010` |
| `market` | text | `moneyline` or `total`. | `moneyline` |
| `outcome` | text | Moneyline: `home` or `away` as the source lists them. Total: `over` or `under`. | `home` |
| `team_id` | whole number, may be empty | Moneyline: the MLB team this price backs, so the row reads right whichever team a source calls home. Empty for totals. | `147` |
| `line` | decimal number, may be empty | Total: the line. Empty for moneyline. | `8.5` |
| `book` | text, up to 30 characters | The bookmaker, like `pinnacle`, or `consensus` for the free set's middle of 12 to 17 books. | `consensus` |
| `price` | decimal number, may be empty | Decimal odds. Empty when the source gives only the line (the free set's opening totals). | `1.82` |
| `fair` | yes/no | Yes when the book's margin is already taken out (the free set's consensus prices). | `yes` |
| `kind` | text | `opening`, `3pm` (07:00 UTC on the game's US date) or `closing`. In 2025 the opening stands in for 3 PM. | `opening` |
| `taken_at_utc` | date and time, UTC, may be empty | When the price was seen, if the source says. The free set's closing prices are taken at first pitch; its opening prices don't say. | `2025-04-01 23:05:00` |
| `books` | whole number, may be empty | How many bookmakers went into a consensus price. | `16` |

### features (mlb.db, Phase 3)

One row is: one game's features (the numbers the model learns from) and labels (what happened).
Filled by: `src/features/build.py`, through `python manage.py build-features`. It's rebuilt from the other tables, so it's never the only copy of anything, and it starts again from scratch when the feature list changes.
Key: `game_id`.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `game_id` | text, 12 characters | Our game ID (see `games`). | `NYA202607040` |
| `season`, `us_date` | whole number, date | The season and the game's US date. | `2026`, `2026-07-04` |
| `away_team_id`, `home_team_id` | whole numbers | MLB team IDs. | `142`, `147` |
| every feature in the Features list at the end | decimal number, may be empty | Made as of 07:00 UTC on the game's US date from games finished on earlier US dates. Empty means unknown, never zero. | `0.274` |
| `home_win` | whole number, may be empty | The moneyline label: 1 if the home team won, 0 if the away team did, empty for a tie. | `1` |
| `away_runs`, `home_runs`, `total_runs` | whole numbers | The totals labels: each team's runs and the two together. | `3`, `5`, `8` |
| `feature_version` | text, 12 characters | A fingerprint of the feature list and the `[features]` settings, so each model records exactly what it learned from. | `461935f3d470` |
| `built_at` | date and time, UTC | When the row was built. | `2026-12-21 11:15:41` |

### id_map (mlb.db, Phase 1)

One row is: one person from the Chadwick register who has a Retrosheet ID or played in MLB.
Filled by: `src/data/players.py`, replaced whole each time the register is loaded.
Key: `key_person`. No two rows share an `mlbam_id` or a `retro_id`.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `key_person` | text, 8 characters | The register's own ID for the person (made of the digits 0-9 and letters a-f). | `a1b2c3d4` |
| `mlbam_id` | whole number, may be empty | MLB (and Statcast) ID. | `592450` |
| `retro_id` | text, may be empty | Retrosheet ID. | `judga001` |
| `bbref_id` | text, may be empty | Baseball-Reference ID. | `judgeaa01` |
| `fangraphs_id` | text, may be empty | FanGraphs ID. | `15640` |
| `name_first`, `name_last` | text, may be empty | Name. | `Aaron`, `Judge` |
| `mlb_played_first`, `mlb_played_last` | whole numbers, may be empty | First and last MLB seasons played. | `2016`, `2026` |

### loads (mlb.db, Phase 1)

One row is: one finished part of the backfill, so a stopped backfill carries on where it left off.
Filled by: `src/data/backfill.py` and `src/data/backfill_extra.py`.
Key: `season`, `part`.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `season` | whole number | The season, or 0 for parts that cover every season. | `2024` |
| `part` | text | `players`, `retrosheet`, `link` or `venues` (Phase 1); `weather`, `odds_free` or `odds_api` (Phase 2, `backfill-extra`). | `link` |
| `rows` | whole number | How many rows the part saved. | `2467` |
| `detail` | text, up to 400 characters, may be empty | A short summary. | `2467 linked, 0 only in Retrosheet, ...` |
| `finished_at` | date and time, UTC | When it finished. | `2026-12-22 03:14:15` |

### load_notes (mlb.db, Phase 1)

One row is: one odd thing noticed while loading or linking, kept for the data report.
Filled by: `src/data/backfill.py` and `src/data/backfill_extra.py`; a part's notes are replaced each time the part runs.
Key: `season`, `part`, `seq`.

| Column | Type | Meaning | Example |
|---|---|---|---|
| `season` | whole number | The season, or 0 for the register and ballparks. | `2024` |
| `part` | text | The backfill part that noticed it. | `retrosheet` |
| `seq` | whole number | 1, 2, 3... in the order noticed. | `1` |
| `text` | text, up to 500 characters | The note. | `TOR202407150: pitcher smitj001 pitched twice; lines added up` |

## Features

Phase 3's `python manage.py build-features` fills the `features` table (see mlb.db above): one row per game, made as of 07:00 UTC on its US date from games finished on earlier US dates only. This list is made from the code's own feature lists (`src/features/*.py`), and a test fails if the two ever differ.

How to read it:

- Names starting with `away_` and `home_` come in pairs, one for each team.
- "Shrunk" means blended with what we knew before (last season, or the league), so 2 games don't count like 30. The weights are under `[features.shrink]` in `config/settings.toml`.
- Empty means unknown (like the weather before 2024, or a starter with no earlier start), never zero.
- "Totals only" features are for the totals model; the moneyline model leaves them out.
- In a reason template, `{team}` is the team, `{starter}` its starting pitcher, `{hand}` the opposing starter's throwing hand (left or right) and `{value}` the feature's value in plain words (27%, .315, 3.85...).

| Feature | Meaning | Known by 07:00 UTC on the game's US date because | Reason template |
|---|---|---|---|
| **Starting pitchers** | | | |
| `away_sp_k_rate_l5`, `home_sp_k_rate_l5` | The starter's strikeout rate per batter faced over his last 5 starts, shrunk toward his season rate. | It only uses his lines from games finished on earlier US dates. | "{starter} struck out {value} of batters over his last 5 starts" |
| `away_sp_bb_rate_l5`, `home_sp_bb_rate_l5` | The starter's walk rate per batter faced over his last 5 starts, shrunk toward his season rate. | It only uses his lines from games finished on earlier US dates. | "{starter} walked {value} of batters over his last 5 starts" |
| `away_sp_hr_rate_l5`, `home_sp_hr_rate_l5` | The starter's home-run rate per batter faced over his last 5 starts, shrunk toward his season rate. | It only uses his lines from games finished on earlier US dates. | "{starter} gave up a homer to {value} of batters over his last 5 starts" |
| `away_sp_k_rate_season`, `home_sp_k_rate_season` | The starter's strikeout rate per batter faced this season, blended with last season early on. | It only uses his lines from games finished on earlier US dates. | "{starter} struck out {value} of batters this season" |
| `away_sp_bb_rate_season`, `home_sp_bb_rate_season` | The starter's walk rate per batter faced this season, blended with last season early on. | It only uses his lines from games finished on earlier US dates. | "{starter} walked {value} of batters this season" |
| `away_sp_hr_rate_season`, `home_sp_hr_rate_season` | The starter's home-run rate per batter faced this season, blended with last season early on. | It only uses his lines from games finished on earlier US dates. | "{starter} gave up a homer to {value} of batters this season" |
| `away_sp_k_rate_last_season`, `home_sp_k_rate_last_season` | The starter's strikeout rate per batter faced last season, shrunk toward the league average. | Last season is over. | "{starter} struck out {value} of batters last season" |
| `away_sp_bb_rate_last_season`, `home_sp_bb_rate_last_season` | The starter's walk rate per batter faced last season, shrunk toward the league average. | Last season is over. | "{starter} walked {value} of batters last season" |
| `away_sp_hr_rate_last_season`, `home_sp_hr_rate_last_season` | The starter's home-run rate per batter faced last season, shrunk toward the league average. | Last season is over. | "{starter} gave up a homer to {value} of batters last season" |
| `away_sp_days_rest`, `home_sp_days_rest` | Days since the starter last pitched (in any role), at most 30. | It only uses his lines from games finished on earlier US dates. | "{starter} pitches on {value} days of rest" |
| `away_sp_last_bf`, `home_sp_last_bf` | Batters the starter faced in his last start: our stand-in for his last pitch count, which our sources don't keep. | It only uses his lines from games finished on earlier US dates. | "{starter} faced {value} batters in his last start" |
| `away_sp_throws_left`, `home_sp_throws_left` | 1 if the starter throws left-handed, 0 if right-handed. | A pitcher's throwing hand is known in advance. | "{starter} is a left-hander" |
| `away_sp_opener`, `home_sp_opener` | 1 if the starter's last 5 appearances averaged under 2 innings: an opener, with a bulk pitcher to follow. | It only uses his lines from games finished on earlier US dates. | "{starter} looks like an opener (under 2 innings a game lately)" |
| `away_sp_little_data`, `home_sp_little_data` | 1 if the starter faced fewer than 150 batters this season and last together, so his numbers lean on the league average. | It only uses his lines from games finished on earlier US dates. | "{starter} has little track record, so his numbers are mostly league average" |
| `away_sp_game_score`, `home_sp_game_score` | The starter's rolling game score (Tom Tango's version; about 50 is average), weighted toward his recent starts. | It only uses his lines from games finished on earlier US dates. | "{starter}'s recent starts rate {value} on game score" |
| `away_rotation_game_score`, `home_rotation_game_score` | The team's starters' rolling game score over about its last 30 starts, for the Elo baseline's starting-pitcher adjustment. | It only uses his lines from games finished on earlier US dates. | "{team}'s rotation rates {value} on game score lately" |
| **Bullpens** | | | |
| `away_bp_fip_30d`, `home_bp_fip_30d` | The team's relievers' FIP over the last 30 days (fielding-independent pitching, on the runs-per-9-innings scale), shrunk toward its bullpen's season, which leans on last season early on. | It only uses relief outings from games finished on earlier US dates. | "{team}'s bullpen has a {value} FIP over the last 30 days" |
| `away_bp_ra9_30d`, `home_bp_ra9_30d` | Runs the team's relievers allowed per 9 innings over the last 30 days, shrunk the same way. | It only uses relief outings from games finished on earlier US dates. | "{team}'s bullpen has allowed {value} runs per 9 innings over the last 30 days" |
| `away_bp_bf_1d`, `home_bp_bf_1d` | Batters the team's relievers faced yesterday: our stand-in for pitches thrown, which our sources don't keep. | It only uses relief outings from games finished on earlier US dates. | "{team}'s bullpen faced {value} batters yesterday" |
| `away_bp_bf_3d`, `home_bp_bf_3d` | Batters the team's relievers faced over the last 3 days. | It only uses relief outings from games finished on earlier US dates. | "{team}'s bullpen faced {value} batters over the last 3 days" |
| `away_bp_bf_5d`, `home_bp_bf_5d` | Batters the team's relievers faced over the last 5 days. | It only uses relief outings from games finished on earlier US dates. | "{team}'s bullpen faced {value} batters over the last 5 days" |
| `away_bp_top3_pitched_yesterday`, `home_bp_top3_pitched_yesterday` | How many of the team's 3 relievers with the most relief innings in the last 30 days pitched yesterday. | It only uses relief outings from games finished on earlier US dates. | "{value} of {team}'s top 3 relievers pitched yesterday" |
| **Team hitting** | | | |
| `away_off_woba_vs_hand_60d`, `home_off_woba_vs_hand_60d` | The team's wOBA (weighted on-base average) over the last 60 days in games against starters who throw with today's opposing starter's hand, shrunk toward its season and last season against that hand. | It only uses games finished on earlier US dates, and the opposing starter is announced before the game. | "{team} hits {value} (wOBA) against {hand}-handed starters over the last 60 days" |
| `away_off_k_rate_vs_hand_60d`, `home_off_k_rate_vs_hand_60d` | The team's strikeouts per plate appearance over the last 60 days in games against starters who throw with today's opposing starter's hand, shrunk the same way. | It only uses games finished on earlier US dates, and the opposing starter is announced before the game. | "{team} strikes out in {value} of plate appearances against {hand}-handed starters lately" |
| **Team form** | | | |
| `away_elo`, `home_elo` | The team's Elo rating before the game (1500 is average), with margin of victory, carried over between seasons at two thirds. | It only uses games finished on earlier US dates. | "{team}'s Elo rating is {value}" |
| `elo_home_win_prob` | The home team's chance to win from the two Elo ratings plus home field (none at a neutral site). | It only uses games finished on earlier US dates. | "Elo gives the home team a {value} chance" |
| `away_run_diff_l10`, `home_run_diff_l10` | The team's run difference per game over its last 10 games this season, shrunk toward half of last season's. | It only uses games finished on earlier US dates. | "{team}'s run difference is {value} a game over its last 10" |
| `away_run_diff_l30`, `home_run_diff_l30` | The team's run difference per game over its last 30 games this season, shrunk the same way. | It only uses games finished on earlier US dates. | "{team}'s run difference is {value} a game over its last 30" |
| `away_split_win_pct`, `home_split_win_pct` | The team's win rate this season on today's side: at home for the home team, on the road for the away team; shrunk toward half of last season's. | It only uses games finished on earlier US dates. | "{team} wins {value} of its games on this side (home or road) this season" |
| `away_rest_days`, `home_rest_days` | Days since the team's last game, at most 5. | It only uses games finished on earlier US dates. | "{team} has had {value} days since its last game" |
| `away_tz_shift`, `home_tz_shift` | Time zones crossed since the team's last game (positive when it moved east), if that game was in the last 3 days. | The schedule and ballparks are known in advance. | "{team} has a {value} time-zone shift since its last game" |
| `away_pythag`, `home_pythag` | The team's Pythagorean win rate this season (from runs scored and allowed), shrunk toward last season's. | It only uses games finished on earlier US dates. | "{team}'s runs scored and allowed are worth a {value} win rate" |
| **Park and weather** | | | |
| `park_factor` | How many runs this park gives compared with an average one (1.10 = 10% more), from the home team's games here against its road games over 3 seasons, shrunk toward 1.00 by games played. | It only uses games finished on earlier US dates; where a game is played is known in advance. | "The park adds {value} times the usual runs" |
| `park_elevation_ft` | The park's height above sea level, in feet: thin air carries the ball. | Ballparks are known in advance. | "The park is {value} feet above sea level" |
| `park_dome` | 1 if the park is a fixed dome. | Ballparks are known in advance. | "The game is under a dome" |
| `park_retractable` | 1 if the park has a retractable roof (open or closed is decided on the day). | Ballparks are known in advance. | "The park has a retractable roof" |
| `neutral_site` | 1 if the game is away from the home team's usual parks that season, like London or Tokyo. | The schedule is known in advance. | "The game is at a neutral site" |
| `temperature_c` | The forecast temperature at first pitch, in °C (empty before 2024). Totals only. | It's Open-Meteo's forecast made 24 hours before first pitch, out before 07:00 UTC. | "The forecast is {value} at first pitch" |
| `wind_out_kmh` | The forecast wind blowing from home plate toward center field, in km/h; below 0 it blows in (empty before 2024). Totals only. | It's Open-Meteo's forecast made 24 hours before first pitch, out before 07:00 UTC. | "The wind is forecast at {value}" |
| `rain_mm` | The forecast rain over the game's first 3 hours, in mm, capped at 10 (empty before 2024). Totals only. | It's Open-Meteo's forecast made 24 hours before first pitch, out before 07:00 UTC. | "{value} of rain is forecast" |
| **Context** | | | |
| `season_day` | Days since the season's first game. | The schedule is known in advance. | "It's day {value} of the season" |
| `season_part` | 0 early (a season's first 45 days), 1 mid, 2 late (September on, and the postseason). | The schedule is known in advance. | "It's late in the season" |
| `postseason` | 1 for a postseason game. | The schedule is known in advance. | "It's a postseason game" |
| `doubleheader_game` | 0 for a single game; 1 or 2 for the first or second game of a doubleheader. | The schedule is known in advance. | "It's game {value} of a doubleheader" |
| `day_game` | 1 for a day game, 0 for a night game. | The schedule is known in advance. | "It's a day game" |
| `scheduled_innings` | Innings scheduled: 9, or 7 in the 2020 and 2021 doubleheaders. | The schedule is known in advance. | "It's scheduled for {value} innings" |
| `short_season_2020` | 1 in 2020, the 60-game season without fans. | The rules in force are known before the season. | "It's the 2020 short season" |
| `extra_runner` | 1 when extra innings start with a runner on second base (from 2020). | The rules in force are known before the season. | "Extra innings would start with a runner on second" |
| `uses_dh` | 1 when both teams use a designated hitter (every game from 2022). | The rules in force are known before the season. | "Both teams use a designated hitter" |
| `pitch_clock_era` | 1 from 2023: the pitch clock, limits on infield shifts and bigger bases. | The rules in force are known before the season. | "It's the pitch-clock era" |
| `abs_challenge_era` | 1 from 2026: teams can challenge ball and strike calls. | The rules in force are known before the season. | "Ball and strike calls can be challenged" |
