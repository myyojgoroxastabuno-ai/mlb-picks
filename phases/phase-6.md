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
