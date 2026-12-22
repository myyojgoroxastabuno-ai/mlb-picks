"""The blend: the market's chance and the model's in one, and success criterion 3."""

from __future__ import annotations

import tomllib
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest

from src.betting.blend import (
    BlendError,
    BlendWeights,
    Fit,
    attach_odds,
    blend_result,
    concat,
    fit_blend,
    read_walk_forward,
    render,
    save_weights,
)
from src.model.calibrate import logistic, logit
from tests.betting_helpers import fake_games

ROOT = Path(__file__).resolve().parents[1]


def test_with_a_model_weight_of_zero_the_blend_is_the_markets_own_chance() -> None:
    market = np.array([0.31, 0.5, 0.62, 0.77])
    model = np.array([0.6, 0.2, 0.5, 0.9])
    weights = BlendWeights(intercept=0.0, market_weight=1.0, model_weight=0.0)
    assert weights.market_only
    assert weights.home_chance(market, model) == pytest.approx(market)
    assert weights.chance("away", market, model) == pytest.approx(1 - market)


def test_the_two_sides_always_add_up_to_one_even_with_an_intercept() -> None:
    weights = BlendWeights(intercept=0.12, market_weight=0.9, model_weight=0.35)
    home = weights.chance("home", 0.55, 0.60)
    away = weights.chance("away", 0.55, 0.60)
    assert float(home + away) == pytest.approx(1.0)
    # worked by hand: logistic(0.12 + 0.9 x logit(0.55) + 0.35 x logit(0.60))
    expected = 1 / (1 + np.exp(-(0.12 + 0.9 * np.log(0.55 / 0.45) + 0.35 * np.log(0.6 / 0.4))))
    assert float(home) == pytest.approx(expected)
    assert not weights.market_only


def test_the_fit_finds_known_weights_and_their_range() -> None:
    games = fake_games(n=20000, weights=(0.05, 1.0, 0.4))
    fit = fit_blend(games.y, games.market, games.model, level=0.95)
    w = fit.weights
    assert w.intercept == pytest.approx(0.05, abs=4 * fit.errors[0])
    assert w.market_weight == pytest.approx(1.0, abs=4 * fit.errors[1])
    assert w.model_weight == pytest.approx(0.4, abs=4 * fit.errors[2])
    low, high = fit.model_range
    assert low < 0.4 < high
    assert high - low == pytest.approx(2 * 1.959964 * fit.errors[2])
    assert fit.verdict == "above zero"
    assert fit.games == 20000


def test_a_model_that_adds_nothing_gets_a_weight_near_zero() -> None:
    games = fake_games(n=6000, weights=(0.0, 1.0, 0.0), seed=11)
    fit = fit_blend(games.y, games.market, games.model)
    assert abs(fit.weights.model_weight) < 3 * fit.errors[2]
    assert fit.verdict == "can't tell"


def test_too_few_games_or_one_kind_of_result_cant_be_fitted() -> None:
    with pytest.raises(BlendError, match="too few"):
        fit_blend(np.array([1.0, 0.0] * 10), np.full(20, 0.5), np.full(20, 0.5))
    with pytest.raises(BlendError, match="too few"):
        fit_blend(np.ones(100), np.full(100, 0.5), np.full(100, 0.6))


def test_criterion_3_is_read_season_by_season() -> None:
    def fit(model_weight: float, error: float) -> Fit:
        return Fit(BlendWeights(0.0, 1.0, model_weight), 2400, 0.95, (0.04, 0.05, error))

    games = fake_games(n=100)
    above, unclear, below = fit(0.5, 0.1), fit(0.1, 0.1), fit(-0.5, 0.1)
    assert above.verdict == "above zero" and unclear.verdict == "can't tell" and below.verdict == "below zero"
    from src.betting.blend import BlendResult

    def result(*fits: Fit) -> BlendResult:
        return BlendResult(above, dict(zip(range(2021, 2021 + len(fits)), fits, strict=True)), games, 0.95, 1000)

    assert result(above, above).criterion3 == "met"
    assert result(above, unclear).criterion3 == "can't tell"  # every season must be above zero
    assert result(above, below).criterion3 == "not met"
    assert result(unclear, below).criterion3 == "not met"


def test_the_pooled_fit_becomes_the_settings_only_with_enough_games_and_a_model_weight_above_zero() -> None:
    games = fake_games(n=6000, weights=(0.05, 1.0, 0.4))
    result = blend_result(games, 0.95, min_games=1000)
    assert set(result.seasons) == {2024, 2025}
    assert result.usable
    assert result.settings_weights == result.pooled.weights
    assert blend_result(games, 0.95, min_games=10000).settings_weights.market_only  # too few games
    against = fake_games(n=6000, weights=(0.0, 1.0, -0.6), seed=3)
    negative = blend_result(against, 0.95, min_games=1000)
    assert negative.pooled.weights.model_weight < 0
    assert not negative.usable
    assert negative.settings_weights.market_only


def test_the_blend_uses_only_counted_games_with_odds() -> None:
    games = fake_games(n=3000)
    games.market[:500] = np.nan  # no odds for these
    games.counted[500:1000] = False  # 2020, shown but not counted
    result = blend_result(games, 0.95, 1000)
    assert result.pooled.games == 2000
    no_odds = fake_games(n=100)
    no_odds.market[:] = np.nan
    with pytest.raises(BlendError, match="No development season has odds"):
        blend_result(no_odds, 0.95, 1000)


def test_the_report_says_the_verdict_in_plain_words() -> None:
    result = blend_result(fake_games(n=20000, weights=(0.05, 1.0, 0.4)), 0.95, 1000)
    text = render(result, "ml-20261222-1", "Tue 22 Dec 2026, 1:00 AM, Manila")
    assert "# Blend report: model ml-20261222-1" in text
    assert "Success criterion 3 is met" in text
    assert "| 2024 |" in text and "| 2025 |" in text
    assert f"model_weight = {result.pooled.weights.model_weight:.4f}" in text
    small = blend_result(fake_games(n=600, weights=(0.0, 1.0, 0.0), seed=5), 0.95, 1000)
    small_text = render(small, "v", "now")
    assert "fewer than the 1,000" in small_text
    assert "model_weight = 0.0000" in small_text  # market-only settings


def test_the_walk_forward_file_gives_the_models_chances(tmp_path: Path) -> None:
    path = tmp_path / "walk_forward.csv"
    path.write_text(
        "game_id,season,us_date,counted,home_win,lightgbm,logistic,home,market,market_close\n"
        "NYA202504010,2025,2025-04-01,1,1,0.55,0.58,0.54,0.6,0.57\n"
        "BOS202004010,2020,2020-07-24,0,0,0.5,0.47,0.54,,\n", encoding="utf-8")
    games = read_walk_forward(path, "logistic")
    assert games.game_ids == ["NYA202504010", "BOS202004010"]
    assert games.model.tolist() == [0.58, 0.47]
    assert games.y.tolist() == [1.0, 0.0]
    assert games.counted.tolist() == [True, False]
    assert np.isnan(games.market).all()  # the market comes fresh from the odds table
    assert games.baselines["home"].tolist() == [0.54, 0.54]  # baselines ride along for comparison
    assert "lightgbm" not in games.baselines
    with pytest.raises(BlendError, match="no lightgbm_raw column"):
        read_walk_forward(path, "lightgbm_raw")
    with pytest.raises(BlendError, match="missing"):
        read_walk_forward(tmp_path / "nothing.csv", "logistic")


def test_attached_odds_line_up_by_game_and_games_sort_by_first_pitch(tmp_path: Path) -> None:
    path = tmp_path / "walk_forward.csv"
    path.write_text(
        "game_id,season,us_date,counted,home_win,logistic\n"
        "B,2025,2025-04-01,1,1,0.58\n"
        "A,2025,2025-04-01,1,0,0.47\n"
        "C,2025,2025-03-31,1,0,0.5\n", encoding="utf-8")
    games = attach_odds(read_walk_forward(path, "logistic"), {"A": 0.45, "B": 0.6}, {"B": 0.62},
                        {"B": {"home": 1.6, "away": 2.4}},
                        {"A": datetime(2025, 4, 1, 17, 5, tzinfo=UTC), "B": datetime(2025, 4, 1, 23, 10, tzinfo=UTC)})
    assert games.market[:2].tolist() == [0.6, 0.45] and np.isnan(games.market[2])
    assert games.market_close[0] == 0.62 and np.isnan(games.market_close[1])
    assert games.home_price[0] == 1.6 and games.away_price[0] == 2.4 and np.isnan(games.home_price[1])
    assert [games.game_ids[i] for i in games.order()] == ["C", "A", "B"]
    assert games.take(np.array([False, True, True])).game_ids == ["A", "C"]


def test_two_sets_of_games_join_into_one_with_every_baseline() -> None:
    first, second = fake_games(40, seed=1), fake_games(20, seed=2, seasons=(2026,))
    first.baselines = {"elo_sp": np.full(40, 0.55)}
    joined = concat(first, second)
    assert len(joined) == 60 and joined.game_ids == first.game_ids + second.game_ids
    assert joined.seasons[-1] == 2026 and joined.first_pitch.dtype == first.first_pitch.dtype
    assert joined.market[:40].tolist() == first.market.tolist()
    assert joined.baselines["elo_sp"][:40].tolist() == [0.55] * 40 and np.isnan(joined.baselines["elo_sp"][40:]).all()


def test_saving_the_weights_changes_only_the_three_numbers(tmp_path: Path) -> None:
    path = tmp_path / "settings.toml"
    original = (ROOT / "config" / "settings.toml").read_text(encoding="utf-8")
    path.write_text(original, encoding="utf-8")
    save_weights(path, BlendWeights(-0.0312, 0.9876, 0.2468))
    saved = tomllib.loads(path.read_text(encoding="utf-8"))
    assert saved["blend"]["intercept"] == -0.0312
    assert saved["blend"]["market_weight"] == 0.9876
    assert saved["blend"]["model_weight"] == 0.2468
    assert saved["blend"]["min_games"] == tomllib.loads(original)["blend"]["min_games"]
    before, after = original.splitlines(), path.read_text(encoding="utf-8").splitlines()
    assert len(before) == len(after)
    changed = [(a, b) for a, b in zip(before, after, strict=True) if a != b]
    assert len(changed) == 3
    for old, new in changed:
        assert old.split("#")[1] == new.split("#")[1]  # each comment kept as it was
        assert old.index("#") == new.index("#")  # and still lined up
    # saving the original numbers again gives the original file back, comments and all
    blend = tomllib.loads(original)["blend"]
    save_weights(path, BlendWeights(blend["intercept"], blend["market_weight"], blend["model_weight"]))
    assert path.read_text(encoding="utf-8") == original


def test_saving_needs_a_blend_section(tmp_path: Path) -> None:
    path = tmp_path / "settings.toml"
    path.write_text("[money]\nmin_edge = 0.03\n", encoding="utf-8")
    with pytest.raises(BlendError, match="no \\[blend\\] section"):
        save_weights(path, BlendWeights())
    path.write_text("[money]\nmin_edge = 0.03\n\n[blend]\nintercept = 0.0\n", encoding="utf-8")
    with pytest.raises(BlendError, match="no market_weight line"):
        save_weights(path, BlendWeights())


def test_logit_and_logistic_undo_each_other() -> None:
    p = np.array([0.2, 0.5, 0.8])
    assert logistic(logit(p)) == pytest.approx(p)


# ---------------------------------------------------------------- no home bonus (Dec 22 decision)


def test_a_fit_without_an_intercept_fixes_it_at_zero_and_finds_the_weights() -> None:
    games = fake_games(n=20000, weights=(0.0, 1.0, 0.4), seed=11)
    fit = fit_blend(games.y, games.market, games.model, intercept=False)
    assert fit.weights.intercept == 0.0 and fit.errors[0] == 0.0 and fit.range(0) == (0.0, 0.0)
    assert fit.weights.market_weight == pytest.approx(1.0, abs=0.15)
    assert fit.weights.model_weight == pytest.approx(0.4, abs=0.1)
    with_one = fit_blend(games.y, games.market, games.model)
    assert with_one.errors[0] > 0  # the usual fit still has its intercept


def test_without_a_home_bonus_criterion_3_is_unchanged_and_the_settings_get_no_intercept() -> None:
    games = fake_games(n=6000, weights=(0.08, 1.0, 0.4))
    with_bonus = blend_result(games, 0.95, 1000)
    without = blend_result(games, 0.95, 1000, home_bonus=False)
    assert with_bonus.home_bonus and not without.home_bonus
    assert without.criterion3 == with_bonus.criterion3
    assert without.criterion_fit.weights == with_bonus.pooled.weights  # criterion 3's numbers stay the same
    assert {s: f.weights for s, f in without.seasons.items()} == {s: f.weights for s, f in with_bonus.seasons.items()}
    assert without.pooled.weights.intercept == 0.0 and without.settings_weights.intercept == 0.0
    assert without.pooled.weights.model_weight != with_bonus.pooled.weights.model_weight  # refitted, not just zeroed
    assert set(without.log_losses()) == {"market", "model", "blend", "with_bonus"}
    text = render(without, "v", "now")
    assert "## The fitted blend, with no home bonus" in text and "| Intercept (a home bonus) | 0, fixed |" in text
    assert f"Fitted on these games it would be {with_bonus.pooled.weights.intercept:+.3f}" in text
    assert "intercept = 0.0000" in text and "The blend with a home bonus (not used)" in text


def test_the_settings_blend_ignores_the_intercept_without_a_home_bonus() -> None:
    class Blend:
        home_bonus, intercept, market_weight, model_weight = False, 0.3, 0.9, 0.2

    class Settings:
        blend = Blend()

    assert BlendWeights.from_settings(Settings()) == BlendWeights(0.0, 0.9, 0.2)
    Blend.home_bonus = True
    assert BlendWeights.from_settings(Settings()) == BlendWeights(0.3, 0.9, 0.2)


def test_the_real_settings_have_no_home_bonus() -> None:
    blend = tomllib.loads((ROOT / "config" / "settings.toml").read_text(encoding="utf-8"))["blend"]
    assert blend["home_bonus"] is False and blend["intercept"] == 0.0
