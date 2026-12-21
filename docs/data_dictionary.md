# Data dictionary

Every table and column in Project PS5's two databases, in plain words. Each phase adds the tables it creates, in the same shape as `job_runs` below, and Phase 3 adds every model feature to the feature list at the end.

- `data/mlb.db`: history. Past seasons' games, players, ballparks and odds, filled from Phase 1.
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

## mlb.db

Phase 1 adds the history tables here: `games`, `linescores`, `team_games`, `batting_lines`, `pitching_lines`, `lineups`, `players`, `teams`, `venues` and `id_map`.

## Features

Phase 3 lists every model feature here, one row each. The reason template is the sentence a pick's reasons use, with the feature's value filled in.

| Feature | Meaning | Known by 07:00 UTC on the game's US date because | Reason template |
|---|---|---|---|
| `example_feature` | What it measures, over which games. | It only uses games final on earlier US dates. | "{team}'s starter struck out {value} of batters over his last 5 starts" |
