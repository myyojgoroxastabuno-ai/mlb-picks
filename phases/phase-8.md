**PHASE 8: DASHBOARD**

**Goal:** A private Streamlit dashboard that shows today’s picks, performance and risk at a glance, on my laptop and my phone.

**Inputs:** the two databases from Phases 1 to 7, mostly `data/live.db`: picks, price checks, leans, book prices, bets, results, bankroll, odds snapshots, model versions and job runs.

**Build** (in `src/dashboard/`: `app.py`, one file per page in `pages/`, `theme.py`, and `queries.py` with every database read in one place; the dark theme in `.streamlit/config.toml`)

1. Look: dark mode, clean and minimal like Notion (plenty of space, one simple font, thin borders, no clutter). Green for wins and profit, red for losses, and no other color unless it means something. PHP, decimal odds and Manila time everywhere. Columns stack on a phone. Footer: the data credits, active model version and last data update.
2. Main page. Top: today’s picks and price checks as cards (pick, odds, minimum odds, edge, stake, confidence, and status: new, changed or cancelled), plus the win rate (all time and last 30 days). Middle: the bankroll chart over time with the 25% stop line drawn on it; paper and real money shown separately, and any parlay on its own line. Side panel, like a trading screen: odds movement for today’s picks since 3 PM, confidence, the last 10 results as green and red dots, the current streak, the distance to the stop line (for example “1,240 PHP above the stop line”) and pause status.
3. Four more pages. Bet log: every pick and what I did (placed, skipped or extra), with filters, and a form that does exactly what the Telegram commands do. Performance: results by bet type, edge size and confidence; model against baselines; CLV over time for picks, leans and book prices; the go-live gate’s four bars as they stand; my gut against the model. Mistakes: losing picks with their “likely why” and my notes, plus the weekly reviews. Health: active model version, last retrain, reliability chart, data source status, odds credits left and recent job runs.
4. Privacy without a password. On the laptop: to open it on my phone, use the same home Wi-Fi only (never public Wi-Fi) or a free private-network app such as Tailscale; explain the safer simple option. In the cloud (Phase 9): a private Streamlit Community Cloud app that only my email can view, with sign-in by Google or an emailed link. Free accounts get one private app.

**Outputs:** `python manage.py dashboard` opens the main page and the four others.

**Tests:** each query returns the right numbers from a small fake database; the app and every page start without errors (Streamlit’s AppTest); the form writes exactly what the Telegram command writes.

**Done when**

- [ ] It looks clean in dark mode on my laptop and my phone.
- [ ] Today’s picks and win rate sit at the top, the bankroll chart shows the stop line, and the side panel shows odds movement, confidence, recent results and streaks.
- [ ] **Partner check:** the bankroll and win rate on screen match a direct database query.
