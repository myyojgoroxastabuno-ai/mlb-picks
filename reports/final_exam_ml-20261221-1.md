# The 2026 final exam: model ml-20261221-1

Run once, 12:57 AM Tue 22 Dec, Manila. The model (Logistic regression (10 numbers)) was trained on 2016–2025 and frozen before this; it had never seen a 2026 game. These results are reported as they came out, and nothing is tuned on them. The market part (the blend and the backtest on 2026) waits for 2026's odds from the paid month.

## In plain words

On 2,469 games of 2026, the model's log loss was **0.6825**, against 0.6814 for Elo with starters: a gain of -0.0011 a game, with a 95% range of -0.0034 to +0.0014. Success criterion 2's 2026 part (the model isn't worse than Elo with starters) is **not met**: the model's log loss was higher than Elo with starters'. Criterion 2 as a whole also needed the development seasons to pass first (a gain over Elo with starters with its whole 95% range above zero, and in at least 4 of 6 seasons). They didn't: the gain was +0.0007 a game with a range of -0.0004 to +0.0018, better in 4 of 6 seasons. So criterion 2 as a whole is not met, whatever 2026 says.

In the development seasons the model's log loss was 0.6748; in 2026 it was 0.6825.
Its favored side was given 56.5% on average and won 56.4% of the time.

## Measures on 2026

| Model | Log loss | Brier score | Accuracy | Calibration error |
|---|---|---|---|---|
| The model (Logistic regression (10 numbers)) | 0.6825 | 0.2447 | 56.4% | 0.019 |
| Always the home team | 0.6915 | 0.2492 | 52.9% | 0.004 |
| Pythagorean | 0.6859 | 0.2464 | 55.9% | 0.007 |
| Elo with starters | 0.6814 | 0.2442 | 56.4% | 0.008 |

Log loss: lower is better (always 50% scores 0.693). Brier: the average squared miss, lower is better. Accuracy: how often the side given more than 50% won. Calibration error: how far the chances were from what happened, on average.

## The model's gain over each baseline

| Baseline | Gain a game | 95% range |
|---|---|---|
| Always the home team | +0.0091 | +0.0035 to +0.0145 |
| Pythagorean | +0.0034 | +0.0002 to +0.0062 |
| Elo with starters | -0.0011 | -0.0034 to +0.0014 |

## By month

| Month | Games | The model | Elo with starters | Gain |
|---|---|---|---|---|
| April | 468 | 0.6938 | 0.6881 | -0.0058 |
| May | 419 | 0.6767 | 0.6801 | +0.0034 |
| June | 394 | 0.6919 | 0.6940 | +0.0021 |
| July | 371 | 0.6893 | 0.6853 | -0.0040 |
| August | 417 | 0.6757 | 0.6752 | -0.0004 |
| September | 368 | 0.6660 | 0.6662 | +0.0002 |
| October | 32 | 0.6757 | 0.6584 | -0.0173 |

April includes the few March openers, and October the postseason's November games.

## Calibration

![Predicted against actual, 2026](final_exam_ml-20261221-1_reliability.svg)

## Honest notes

- One season is about 2,469 games, so gains of a few thousandths can come from luck; the 95% ranges say how much.
- Like training, the exam knows who actually started each game, because history doesn't record the probable starters; live picks use the announced probable starters.
- After this, nothing is tuned again until the paper test ends, and 2026 is no longer a clean test.
