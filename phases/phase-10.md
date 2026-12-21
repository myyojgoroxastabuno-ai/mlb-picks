**PHASE 10: MORE DATA, BET TYPES AND PLAYER PROPS**

**Goal:** Add the version 2 pieces one at a time, each as a challenger that must pass the Brief’s success criteria before it changes a pick: richer data, more bet types and player props, then Kelly staking and the parlay once the go-live gate has passed.

**Inputs:** the version 1 system and its logged predictions. pybaseball for Statcast only: its last release was September 2023 and its FanGraphs functions are blocked, so wrap it to allow switching to Baseball Savant’s own CSV download. MLB Stats API lineups and transactions (injured-list moves). Odds for new markets and props from The Odds API, fetched per game so they cost more credits, or prices I enter myself.

**Build, part 1: richer data** (in `src/data/` and `src/features/`)

1. `statcast.py` and `statcast_summary.py`: Statcast for 2015 to 2026 in small date chunks with pauses, saved as Parquet files by season in `data/raw/statcast/` (too big for SQLite) and resumable; then per-player, per-game tables (pitches, velocity, strikeouts, walks, whiffs, hard-hit balls and expected stats), each explained in the data dictionary. The first download takes a few hours, so I run it overnight in a second window.
2. `injuries.py`: injured-list stints (player, team, list type, start and end dates) from MLB Stats API transactions.
3. `lineups.py`: the 9 hitters’ strength against the starter’s throwing hand, with platoon splits shrunk toward league average, and how many regulars are missing. Lineups aren’t posted by 3 PM, so the 3 PM prediction uses a projected lineup, flagged as projected; the update job re-checks a pick when the real lineup posts.
4. `umpires.py`, optional: the plate umpire’s past called-strike tendency, only if the data is easy to get.
5. Add Statcast expected stats and velocity change to `pitchers.py`, rebuild the features, pass the leakage test, and compare the challenger with the live model on past seasons (success criteria 2 and 3).

**Build, part 2: more bet types** (only those my book offers)

1. Run line: the chance each team wins by 2 or more. F5: the same ideas on runs after 5 innings, including the chance of a tie (some books refund F5 bets on a tie). First inning: the chance at least one run scores. Add their labels to `build.py`, and backtest them where odds exist.
2. Add their odds to the 3 PM and closing calls only if the odds budget still holds; otherwise rely on price checks and the prices I enter.

**Build, part 3: player props** (in `src/features/props.py`, `src/model/props.py` and `src/betting/props_rules.py`)

1. Pitcher strikeouts: expected strikeouts = expected batters faced × strikeout chance per batter, then the chance of going over or under any line. Inputs: the pitcher’s strikeout rate, recent pitch counts and innings, the opposing lineup’s strikeout rate against his throwing hand, park and umpire.
2. Batter hits and total bases: expected plate appearances from the batting-order spot, the matchup against the starter’s hand, park and weather.
3. Same rules as before: no leakage, walk-forward testing, calibration, baselines (for example the player’s season average against the line), versioning and rollback. Fetch prop odds only for players where the model sees a possible edge. Props count toward the 3-picks-a-day limit (setting). If the player doesn’t play, or the pitcher doesn’t start, the pick is void.

**Build, part 4: going live with a challenger, and staking after the gate**

1. Shadow first: a challenger that passes its tests on past seasons runs next to the live model, logging its own 3 PM predictions and leans and sending nothing. It can replace the live model only after the paper test, and only if, over at least 8 weeks of shadow games, its log loss beats the live model’s and its leans pass bar (a) of the go-live gate.
2. Kelly mode in `stakes.py`, only after the gate passes: quarter Kelly on the blended chance and my book’s price, kept between 1% and 3% of the current bankroll.
3. The parlay, if I want it: at most one a day (about 1%), from strong picks only, never with two legs from the same game, tracked separately.

**Outputs:** a report in `reports/` for each challenger against the live model; new bet types and props as shadow leans first, then as picks with their reasons in Telegram and on the dashboard; Kelly stakes and the parlay after the gate.

**Tests:** the leakage test on every new feature; a projected lineup is flagged and never treated as posted; 25 batters faced at a 28% strikeout rate gives about 7 expected strikeouts; a scratched player makes the pick void; the odds budget still holds with new markets and props on; a challenger can’t replace the live model during the paper test; Kelly stakes stay between 1% and 3%; a parlay never has two legs from one game.

**Done when**

- [ ] Each challenger has a report against the live model, and only winners went live, after their shadow weeks.
- [ ] Strikeout props are tested on past seasons for accuracy and calibration (prop odds history is rarely free), then run in shadow before any is sent as a pick.
- [ ] **Partner check:** the strikeout example matches a hand calculation (25 × 0.28 = 7), and the void rules match our book’s rules.
