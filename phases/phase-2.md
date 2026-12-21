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
