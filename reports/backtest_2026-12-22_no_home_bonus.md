# Backtest: model ml-20261221-1

Made 2:08 PM Tue 22 Dec, Manila. Seasons replayed: 2025. Waiting for odds (the paid month): 2019, 2021, 2022, 2023, 2024.

Each season is replayed day by day from a starting bankroll of 10,000 PHP, using only what was known at 3 PM Manila each day: the model's walk-forward chances (made without seeing their season), the market's 3 PM prices and the money rules. Every pick is priced at the reference price made 3% worse and settled with the real result. Nothing here was bet, and nothing here goes into the paper test's records.

## In plain words

In 2025 the system would have made **7 strong picks** on 7 of 210 game days and won 2 (29%): a profit of -76 PHP (-0.8 units of 100 PHP), an ROI of -10.9%, likely between -100.0% and +110.4%. Its picks beat the closing price on average: their CLV was +2.74%, likely between -1.90% and +8.17%.

Its 1,988 shadow leans had an average CLV of +0.73 points (likely between +0.63 and +0.84), so the market moved toward the model more often than away from it.

Betting every game's home team at the same prices would have returned +0.0%, and every favorite -5.3%: that's the bookmaker's margin at work.

## Season by season

| Season | Game days | Strong picks | Won | Win rate | Profit (PHP) | Units | ROI | ROI likely range | Biggest drop (PHP) | Longest losing streak | Picks' CLV |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 2025 | 210 | 7 | 2 | 28.6% | -76 | -0.8 | -10.9% | -100.0% to +110.4% | 400 | 4 | +2.74% |

Units: profit divided by the fixed stake (1% of the starting bankroll). ROI: profit for each peso staked. CLV at the bet's price: price x the closing no-vig chance - 1, above 0 when we beat the close.

## Parlays (tracked separately)

| Season | Parlays | Won | Profit (PHP) | ROI |
|---|---|---|---|---|
| 2025 | 0 | 0 | 0 | – |

## Shadow leans

Every game where the model's own chance beat the market's 3 PM no-vig chance by 1 point or more. CLV: the side's closing no-vig chance minus its 3 PM one, in percentage points. Go-live bar (a) needs the average above zero with its whole 95% range above zero.

| Season | Leans | Average CLV (points) | 95% range | Share that gained |
|---|---|---|---|---|
| 2025 | 1,988 | +0.73 | +0.63 to +0.84 | 61% |

For comparison, the same rule on the simpler baselines' walk-forward chances, over the same games:

| Whose leans | Leans | Average CLV (points) | 95% range |
|---|---|---|---|
| The model | 1,988 | +0.73 | +0.63 to +0.84 |
| Elo with starters | 2,000 | +0.57 | +0.46 to +0.67 |
| Pythagorean | 2,113 | +0.43 | +0.33 to +0.54 |
| Always the home team (its training home rate) | 2,235 | +0.12 | +0.03 to +0.23 |

Even the leans of Elo with starters gained +0.57 points: an early price (here the opening line) is easier to beat than a later one, so the model's own +0.73 counts only as far as it beats the baselines. The paper test's 3 PM prices are the real test.

## Against flat betting

The same prices, the fixed stake on every game, no stop rules.

| Strategy | Bets | Win rate | Profit (units) | ROI | ROI likely range | CLV |
|---|---|---|---|---|---|---|
| The strong picks | 7 | 28.6% | -0.8 | -10.9% | -100.0% to +110.4% | +2.74% |
| Always the home team | 2,477 | 54.3% | +0.2 | +0.0% | -3.8% to +3.9% | -2.31% |
| Always the favorite | 2,477 | 56.1% | -130.4 | -5.3% | -8.6% to -2.0% | -3.00% |

## By bet type

| Bet type | Bets | Won | Profit (PHP) | ROI | CLV |
|---|---|---|---|---|---|
| Moneyline singles | 7 | 2 | -76 | -10.9% | +2.74% |
| Parlays | 0 | 0 | 0 | – | – |

Totals join in week 10, with their own model.

## By edge size

| Edge at the price we could get | Bets | Won | Win rate | Profit (PHP) | ROI | Picks' CLV |
|---|---|---|---|---|---|---|
| 3–5% | 4 | 2 | 50.0% | +224 | +55.9% | +3.92% |
| 5–8% | 3 | 0 | 0.0% | -300 | -100.0% | +1.16% |
| 8% or more | 0 | 0 | – | 0 | – | – |

## By side

| Side | Bets | Won | Win rate | Profit (PHP) | ROI | Picks' CLV |
|---|---|---|---|---|---|---|
| The home team | 1 | 1 | 100.0% | +126 | +125.5% | +17.16% |
| The away team | 6 | 1 | 16.7% | -202 | -33.6% | +0.33% |

Picks that lean heavily to one side can come from one season's home record (the blend's intercept) rather than from the model; compare with always betting the home team above.

## If my book's prices were worse

2025's 3 PM prices are the free set's fair opening prices, with no bookmaker margin, so they're kinder than a real book's. The same seasons at worse prices:

| Prices made worse by | Strong picks | Won | Profit (PHP) | ROI | Picks' CLV |
|---|---|---|---|---|---|
| 3% (the setting) | 7 | 2 | -76 | -10.9% | +2.74% |
| 4% | 3 | 0 | -300 | -100.0% | +0.12% |
| 5%: about a real book's 3 PM price made 3% worse | 3 | 0 | -300 | -100.0% | -0.92% |

## The blend in the backtest

Refitted at the start of each month on every earlier game with odds, never a later one. Live picks use the weights in `config/settings.toml`, refitted only between seasons.

| Season | From | Blend used |
|---|---|---|
| 2025 | Mar 18 | market alone: 0 earlier games with odds, fewer than 1,000 |
| 2025 | Apr 01 | market alone: 67 earlier games with odds, fewer than 1,000 |
| 2025 | May 01 | market alone: 458 earlier games with odds, fewer than 1,000 |
| 2025 | Jun 01 | market alone: 869 earlier games with odds, fewer than 1,000 |
| 2025 | Jul 01 | fitted on 1,266 earlier games: intercept +0.000, market weight 0.838, model weight +0.229 |
| 2025 | Aug 01 | fitted on 1,635 earlier games: intercept +0.000, market weight 0.830, model weight +0.113 |
| 2025 | Sep 01 | fitted on 2,056 earlier games: intercept +0.000, market weight 0.756, model weight +0.201 |
| 2025 | Oct 01 | fitted on 2,434 earlier games: intercept +0.000, market weight 0.838, model weight +0.149 |
| 2025 | Nov 01 | fitted on 2,476 earlier games: intercept +0.000, market weight 0.838, model weight +0.146 |

## Stop rules

Neither stop rule fired.

## The luck check

A single bet's result swings a lot: it wins about 1.00 units more or less than average (a bet near even odds (too few picks here to measure)). Over 150 bets those swings still leave ROI's likely range about 16 points either side, so "ROI +4%" from 150 bets really means "somewhere between -12% and +20%". A real 3% edge and no edge at all look the same. To tell a 3% edge from zero by profit alone takes about 4,268 bets, years of our pick rate.

CLV moves far less from bet to bet: about 4.7% (measured on every game's closing price this backtest). Over 150 bets its likely range is about 0.75 points either side, and about 84 bets tell an average CLV of +1% from zero. That's why the go-live gate judges CLV, not profit: beating the closing price is what a real edge looks like, and it shows long before profit can.

## Bankroll

![Bankroll through 2025](backtest_2026-12-22_no_home_bonus_2025.svg)

## Honest notes

- One season with odds (until the paid month) is far too little to prove anything; the paper test decides.
- 2025's "3 PM" price is the free set's opening consensus, which may have been posted a day or more before the game. The real 3 PM price knows a little more.
- The backtest assumes each pick was bet at exactly the price shown, at 3 PM, with no limits.
- Its leans and bets stay in this report; the gate counts them only as a rehearsal, never as paper-test results.
