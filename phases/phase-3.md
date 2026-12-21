**PHASE 3: FEATURES WITHOUT FUTURE LEAKAGE**

**Goal:** One row per game holding the numbers the model learns from, built only from what was known at the prediction moment, 3 PM Manila (see the Prediction contract).

**Inputs:** the Phase 1 and Phase 2 tables.

**Build** (one file per group in `src/features/`)

1. `pitchers.py`: each probable starter’s strikeout, walk and home-run rates over his last 5 starts, this season and last season; days of rest; last pitch count; throwing hand; an opener flag if his last 5 appearances averaged under 2 innings.
2. `bullpen.py`: bullpen quality over the last 30 days, and tiredness: pitches thrown in the last 1, 3 and 5 days, and whether any of the 3 relievers with the most relief innings in the last 30 days pitched yesterday.
3. `team_offense.py`: team hitting against the opposing starter’s throwing hand over the last 60 days. No player lineups in version 1.
4. `team_form.py`: an Elo rating (with home field and margin of victory), run difference over the last 10 and 30 games, home and away splits, rest days, time zones crossed and the Pythagorean win rate.
5. `park_weather.py`: park run factor by venue from earlier games only, shrunk toward neutral by games played; roof and elevation; and, for totals only, the day-ahead temperature and wind out or in.
6. `context.py`: early, mid or late season; postseason; doubleheader; day or night; scheduled innings; and rule-change eras (the 2020 short season, the extra-innings runner from 2020, the 2022 universal DH, the 2023 pitch clock, shift limits and bigger bases, and the 2026 ball-strike challenges).
7. Shrinkage everywhere: early in a season, blend every starter, bullpen, team-hitting and park number with last season (weights as settings), so 2 games don’t count like 30.
8. `build.py`: join everything into a `features` table with the labels (winner, each team’s runs and the total), run as `python manage.py build-features --from 2015 --to 2026`, or with `--date` for one day. Umpires, lineups and the labels for other bet types wait for version 2.

**Leakage rules, the most important part:** follow the Brief’s Prediction contract. Every number uses only games from earlier US dates that were final before 07:00 UTC on this game’s US date, so game 2 of a doubleheader never sees game 1; no season totals from websites, because they include future games; park factors and league averages are rebuilt “as of” each date; odds are never model inputs, because the model forms its own opinion and the market comes in afterwards, in the blend.

**Outputs:** the features table, and every feature explained in `docs/data_dictionary.md` with a sentence template for pick reasons, such as “{team}’s starter struck out {value} of batters over his last 5 starts”.

**Tests:** the leakage test (for random past games, rebuild the features from data available at each game’s prediction moment; they must match the stored row exactly); both games of a doubleheader get the same past; adding later data never changes an earlier game; a rookie with no history gets sensible defaults and a “little data” flag; a one-off venue gets a neutral park factor.

**Done when**

- [ ] Features exist for every game from 2015 to 2026.
- [ ] `python manage.py build-features --date 2026-07-04` prints a readable table for that day.
- [ ] **Partner check:** the leakage test passes, and one pitcher’s “last 5 starts” numbers match a hand calculation.
