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
