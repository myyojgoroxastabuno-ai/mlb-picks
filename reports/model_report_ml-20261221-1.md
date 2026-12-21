# Model report: ml-20261221-1 (moneyline)

Made 10:53 PM Mon 21 Dec, Manila. Every number below comes from walk-forward testing: each season was predicted by models trained only on earlier seasons (from 2016), tuned and calibrated on the season just before it. 2020 is shown but not counted. 2026, the final exam, was not read: it runs once with `python manage.py train --final` (Phase 5).

## In plain words

**Logistic regression (10 numbers) is the model.** Over the counted seasons (2019, 2021, 2022, 2023, 2024, 2025) its log loss is 0.6748, against 0.6754 for LightGBM. LightGBM didn't beat the logistic regression, so the logistic regression is the model (the Brief).

**Success criterion 2 (moneyline) is not met on the development seasons.** It needs a lower log loss than Elo with a starting-pitcher adjustment over all counted games, with the 95% range above zero, and in at least 4 of 6 seasons. The gain is +0.0007 a game (95% range -0.0004 to +0.0018, 14,822 games), and the model was better in 4 of 6 seasons. The criterion's last part, not being worse on 2026, waits for the final exam.

**Against the market** (2025, 2,477 games with odds): the model's log loss is 0.6796 and the market's at 3 PM is 0.6773. The market alone was sharper than the model, as expected: the market is the toughest test. What matters next is whether the model adds anything to the market (success criterion 3, Phase 5's blend). 2025's 3 PM price is the free set's opening price; other seasons wait for the paid month.

## What the measures mean

- Log loss: how surprised the predictions were by what happened. Lower is better; always saying 50% scores 0.693.
- Brier score: the average squared gap between the chance given and what happened (1 or 0). Lower is better; always 50% scores 0.250.
- Accuracy: how often the side given more than 50% won. It ignores how confident the chance was.
- Calibration error: in groups of similar chances, how far the average chance was from how often it happened, in points. 0 is perfectly honest.
- 95% range: the log-loss gain over a baseline, recomputed on 2,000 reshuffled samples of the same games; a range fully above zero means the gain is very unlikely to be luck.

## Log loss by season

Lower is better. The model's column is in bold; – means no odds that season.

| Season | Games | LightGBM | Logistic regression (10 numbers) | Elo with a starting-pitcher adjustment | Pythagorean win rate | Always the home team | The market at 3 PM | The market at the close | Model beats Elo + starters |
|---|---|---|---|---|---|---|---|---|---|
| 2019 | 2,466 | 0.6684 | **0.6662** | 0.6676 | 0.6698 | 0.6916 | – | – | yes |
| 2020 (not counted) | 951 | 0.6782 | **0.6749** | 0.6771 | 0.6793 | 0.6880 | – | – | yes |
| 2021 | 2,466 | 0.6755 | **0.6734** | 0.6734 | 0.6771 | 0.6899 | – | – | no |
| 2022 | 2,470 | 0.6714 | **0.6710** | 0.6723 | 0.6743 | 0.6908 | – | – | yes |
| 2023 | 2,471 | 0.6804 | **0.6802** | 0.6817 | 0.6825 | 0.6931 | – | – | yes |
| 2024 | 2,472 | 0.6776 | **0.6783** | 0.6790 | 0.6812 | 0.6924 | – | – | yes |
| 2025 | 2,477 | 0.6792 | **0.6796** | 0.6788 | 0.6816 | 0.6898 | 0.6773 | 0.6762 | no |
| **Counted seasons** | 14,822 | 0.6754 | **0.6748** | 0.6755 | 0.6778 | 0.6913 | 0.6773 | 0.6762 | 4 of 6 |

## Logistic regression (10 numbers) against each baseline

The gain is the baseline's log loss minus the model's, per game, over the counted seasons (above zero: the model is better), with its 95% range from 2,000 paired resamples. Against the market, only games with odds count.

| Baseline | Games | Gain (95% range) | Verdict |
|---|---|---|---|
| LightGBM | 14,822 | +0.0006 (-0.0005 to +0.0017) | can't tell |
| Elo with a starting-pitcher adjustment | 14,822 | +0.0007 (-0.0004 to +0.0018) | can't tell |
| Pythagorean win rate | 14,822 | +0.0030 (+0.0014 to +0.0046) | better |
| Always the home team | 14,822 | +0.0165 (+0.0135 to +0.0194) | better |
| The market at 3 PM | 2,477 | -0.0023 (-0.0054 to +0.0010) | can't tell |
| The market at the close | 2,477 | -0.0033 (-0.0066 to -0.0000) | worse |

## Other measures (counted seasons)

| Model | Games | Log loss | Brier | Accuracy | Calibration error (points) |
|---|---|---|---|---|---|
| LightGBM | 14,822 | 0.6754 | 0.2413 | 57.9% | 0.3 |
| Logistic regression (10 numbers) | 14,822 | 0.6748 | 0.2410 | 57.7% | 0.3 |
| Elo with a starting-pitcher adjustment | 14,822 | 0.6755 | 0.2413 | 57.3% | 0.8 |
| Pythagorean win rate | 14,822 | 0.6778 | 0.2424 | 56.8% | 0.6 |
| Always the home team | 14,822 | 0.6913 | 0.2491 | 53.1% | 0.3 |
| The market at 3 PM | 2,477 | 0.6773 | 0.2423 | 56.1% | 2.0 |
| The market at the close | 2,477 | 0.6762 | 0.2418 | 56.1% | 2.2 |

## By month (counted seasons)

April includes the few March openers, and October the postseason's November games. Early-season numbers lean most on last season, so April is the month to watch.

| Month | Games | Logistic regression (10 numbers) | Elo + starters | Gain over Elo + starters | Games with odds | Logistic regression (10 numbers) on those | Market at 3 PM |
|---|---|---|---|---|---|---|---|
| April | 2,472 | 0.6803 | 0.6802 | -0.0001 | 458 | 0.6700 | 0.6596 |
| May | 2,486 | 0.6753 | 0.6752 | -0.0001 | 411 | 0.6720 | 0.6780 |
| June | 2,394 | 0.6731 | 0.6743 | +0.0011 | 397 | 0.6876 | 0.6863 |
| July | 2,232 | 0.6849 | 0.6881 | +0.0032 | 369 | 0.6959 | 0.6930 |
| August | 2,495 | 0.6636 | 0.6632 | -0.0004 | 421 | 0.6784 | 0.6787 |
| September | 2,364 | 0.6697 | 0.6694 | -0.0003 | 378 | 0.6753 | 0.6705 |
| October | 379 | 0.6915 | 0.6985 | +0.0070 | 43 | 0.6889 | 0.6876 |

## By team (counted seasons)

Each game counts for both of its teams. A team where the model does worse than Elo is worth a look, but with about 900 games a team, gaps under 0.01 are mostly luck.

| Team | Games | Logistic regression (10 numbers) | Elo + starters | Gain over Elo + starters | Logistic regression (10 numbers), games with odds | Market at 3 PM |
|---|---|---|---|---|---|---|
| Arizona Diamondbacks | 989 | 0.6796 | 0.6803 | +0.0007 | 0.7002 | 0.6981 |
| Athletics | 973 | 0.6669 | 0.6687 | +0.0018 | 0.6856 | 0.6864 |
| Atlanta Braves | 1,002 | 0.6712 | 0.6723 | +0.0011 | 0.6893 | 0.6868 |
| Baltimore Orioles | 977 | 0.6694 | 0.6684 | -0.0010 | 0.6874 | 0.6837 |
| Boston Red Sox | 986 | 0.6848 | 0.6852 | +0.0004 | 0.6882 | 0.6802 |
| Chicago Cubs | 980 | 0.6811 | 0.6800 | -0.0011 | 0.6664 | 0.6609 |
| Chicago White Sox | 975 | 0.6623 | 0.6621 | -0.0003 | 0.6492 | 0.6384 |
| Cincinnati Reds | 974 | 0.6892 | 0.6910 | +0.0018 | 0.6903 | 0.6854 |
| Cleveland Guardians | 991 | 0.6803 | 0.6776 | -0.0027 | 0.6839 | 0.6865 |
| Colorado Rockies | 971 | 0.6441 | 0.6466 | +0.0025 | 0.5828 | 0.5797 |
| Detroit Tigers | 986 | 0.6715 | 0.6724 | +0.0009 | 0.6792 | 0.6885 |
| Houston Astros | 1,031 | 0.6729 | 0.6765 | +0.0035 | 0.7032 | 0.7062 |
| Kansas City Royals | 978 | 0.6688 | 0.6726 | +0.0039 | 0.6802 | 0.6777 |
| Los Angeles Angels | 972 | 0.6786 | 0.6810 | +0.0024 | 0.6971 | 0.6969 |
| Los Angeles Dodgers | 1,029 | 0.6528 | 0.6496 | -0.0032 | 0.6746 | 0.6696 |
| Miami Marlins | 974 | 0.6745 | 0.6759 | +0.0014 | 0.7119 | 0.7082 |
| Milwaukee Brewers | 991 | 0.6845 | 0.6846 | +0.0001 | 0.6679 | 0.6721 |
| Minnesota Twins | 981 | 0.6740 | 0.6768 | +0.0029 | 0.6873 | 0.6890 |
| New York Mets | 988 | 0.6772 | 0.6763 | -0.0009 | 0.6846 | 0.6800 |
| New York Yankees | 1,012 | 0.6744 | 0.6782 | +0.0038 | 0.6654 | 0.6598 |
| Philadelphia Phillies | 1,010 | 0.6731 | 0.6779 | +0.0047 | 0.6618 | 0.6615 |
| Pittsburgh Pirates | 972 | 0.6739 | 0.6734 | -0.0005 | 0.6768 | 0.6816 |
| San Diego Padres | 994 | 0.6841 | 0.6830 | -0.0011 | 0.6879 | 0.6816 |
| San Francisco Giants | 977 | 0.6786 | 0.6806 | +0.0020 | 0.6810 | 0.6755 |
| Seattle Mariners | 989 | 0.6799 | 0.6792 | -0.0007 | 0.6820 | 0.6789 |
| St. Louis Cardinals | 984 | 0.6882 | 0.6869 | -0.0014 | 0.6849 | 0.6870 |
| Tampa Bay Rays | 986 | 0.6752 | 0.6757 | +0.0005 | 0.7022 | 0.6897 |
| Texas Rangers | 989 | 0.6755 | 0.6736 | -0.0019 | 0.6704 | 0.6609 |
| Toronto Blue Jays | 994 | 0.6801 | 0.6799 | -0.0002 | 0.6828 | 0.6830 |
| Washington Nationals | 989 | 0.6772 | 0.6788 | +0.0016 | 0.6847 | 0.6870 |

## Calibration: are the chances honest?

Calibration method: sigmoid. Each test season's correction was fitted on the season before it, from a model that hadn't seen that season either. Below, the same predictions before and after the correction.

![Reliability: the model and Elo + starters](model_report_ml-20261221-1_reliability.svg)

![Reliability on games with odds: the model and the market](model_report_ml-20261221-1_market.svg)

| Season | Log loss before | Log loss after | Brier before | Brier after | The correction |
|---|---|---|---|---|---|
| 2019 | 0.6664 | 0.6662 | 0.2369 | 0.2369 | Sigmoid calibration fitted on 2,464 games: it spreads chances 9% further from 50% (the model was too shy), and moves a raw 50% to 48.5%. |
| 2020 | 0.6740 | 0.6749 | 0.2405 | 0.2410 | Sigmoid calibration fitted on 2,466 games: it spreads chances 8% further from 50% (the model was too shy), and moves a raw 50% to 49.3%. |
| 2021 | 0.6727 | 0.6734 | 0.2400 | 0.2403 | Sigmoid calibration fitted on 951 games: it pulls chances 14% of the way toward 50% (the model was too sure), and moves a raw 50% to 52.5%. |
| 2022 | 0.6709 | 0.6710 | 0.2389 | 0.2390 | Sigmoid calibration fitted on 2,466 games: it keeps the spread of chances as it was, and moves a raw 50% to 50.6%. |
| 2023 | 0.6804 | 0.6802 | 0.2438 | 0.2436 | Sigmoid calibration fitted on 2,470 games: it keeps the spread of chances as it was, and moves a raw 50% to 49.8%. |
| 2024 | 0.6781 | 0.6783 | 0.2426 | 0.2427 | Sigmoid calibration fitted on 2,471 games: it pulls chances 7% of the way toward 50% (the model was too sure), and moves a raw 50% to 48.5%. |
| 2025 | 0.6786 | 0.6796 | 0.2430 | 0.2434 | Sigmoid calibration fitted on 2,472 games: it spreads chances 4% further from 50% (the model was too shy), and moves a raw 50% to 48.8%. |

Over the counted seasons the log loss is 0.6745 before the correction and 0.6748 after. The correction made it worse in 5 of 7 seasons. The model was already close to honest, so the correction, fitted on one season, mostly carried that season's noise (like its home-field level) into the next. It stays as designed: changing it now would mean choosing on these test results.

Reliability numbers behind the chart (counted seasons, groups of 5 points):

| Chance given | Logistic regression (10 numbers) games | Average chance | Home team won | Elo + starters games | Home team won |
|---|---|---|---|---|---|
| 25%–30% | 84 | 28.4% | 38.1% | 85 | 22.4% |
| 30%–35% | 289 | 32.9% | 34.9% | 299 | 35.1% |
| 35%–40% | 783 | 37.8% | 37.2% | 770 | 39.4% |
| 40%–45% | 1,645 | 42.8% | 43.8% | 1,620 | 43.8% |
| 45%–50% | 2,648 | 47.6% | 46.9% | 2,503 | 47.6% |
| 50%–55% | 3,190 | 52.5% | 53.1% | 3,098 | 52.2% |
| 55%–60% | 2,781 | 57.4% | 56.7% | 2,888 | 55.6% |
| 60%–65% | 1,928 | 62.2% | 60.8% | 1,979 | 62.1% |
| 65%–70% | 982 | 67.2% | 68.7% | 1,073 | 67.0% |
| 70%–75% | 388 | 72.0% | 77.1% | 396 | 75.0% |
| 75%–80% | 80 | 76.8% | 70.0% | 98 | 71.4% |

## Tuning: the setting chosen for each season

Chosen on the season before the test season (the last season of each training window), never on the test season. LightGBM's grid has 16 settings; the logistic regression's has 4.

| Test season | Tuned on | LightGBM | Logistic regression |
|---|---|---|---|
| 2019 | 2018 | 5 leaves, 250 trees, 100 games a leaf, L2 30 | penalty 100 |
| 2020 | 2019 | 5 leaves, 250 trees, 400 games a leaf, L2 1 | penalty 1 |
| 2021 | 2020 | 5 leaves, 250 trees, 400 games a leaf, L2 30 | penalty 100 |
| 2022 | 2021 | 5 leaves, 250 trees, 100 games a leaf, L2 1 | penalty 1 |
| 2023 | 2022 | 5 leaves, 250 trees, 400 games a leaf, L2 30 | penalty 100 |
| 2024 | 2023 | 5 leaves, 250 trees, 100 games a leaf, L2 1 | penalty 1000 |
| 2025 | 2024 | 15 leaves, 250 trees, 100 games a leaf, L2 1 | penalty 100 |

## The candidate model for live picks

- Logistic regression (10 numbers), trained on 2016 to 2025, tuned and calibrated on 2025, older seasons weighted 0.8 per season back.
- Weights below.
- Sigmoid calibration fitted on 2,477 games: it keeps the spread of chances as it was, and moves a raw 50% to 51.5%.
- Status: candidate. It becomes live with `python manage.py promote <version>` before the paper test, and stays frozen for the whole paper test.

Its weights, on inputs scaled to the same spread (so they compare): a positive weight means a bigger home-minus-away number raises the home team's chance.

| Input | Weight |
|---|---|
| Elo's home-win chance, in log-odds | +0.106 |
| starter strikeout rate this season, home minus away | +0.078 |
| Pythagorean win rate, home minus away | +0.065 |
| run difference over the last 30 games, home minus away | +0.046 |
| starter walk rate this season, home minus away | -0.043 |
| starter game score, home minus away | +0.043 |
| team wOBA against the starter's hand, home minus away | +0.039 |
| bullpen FIP over 30 days, home minus away | -0.037 |
| starter home-run rate this season, home minus away | -0.019 |
| bullpen batters faced over 3 days, home minus away | +0.007 |

## Honest notes

- Criterion 2's last part (not worse than Elo + starters on 2026) waits for the final exam, which runs once and is reported as it is.
- The market comparison covers only seasons with odds. 2025's 3 PM price is the free set's opening price, which knows a little less than a 3 PM price would.
- 2020 (60 games, no fans) is shown but not counted, as the Brief says; it is still used for training and, for 2021, as the tuning season (the last season of that training window).
- Every chance in this report was made without seeing its own season's results. The partner check reads `windows()` in `src/model/train.py`, where every range is checked again in code.
