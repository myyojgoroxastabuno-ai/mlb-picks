"""Tests for the odds math, on worked examples a calculator can check."""

import pytest

from src.betting.odds import (
    OddsError,
    american_to_decimal,
    fair_price,
    implied_chance,
    margin,
    no_vig_chances,
    worse_price,
)


def test_implied_chance_is_one_over_the_price():
    assert implied_chance(1.95) == pytest.approx(0.5128, abs=1e-4)
    assert implied_chance(2.50) == pytest.approx(0.40)
    with pytest.raises(OddsError, match=r"1\.01 to 50"):
        implied_chance(0.9)


def test_the_margin_comes_out_proportionally():
    assert no_vig_chances([1.91, 1.91]) == pytest.approx([0.5, 0.5])
    # 1.80 and 2.10: implied 0.5556 + 0.4762 = 1.0317, so 0.5556 / 1.0317 = 0.5385
    assert no_vig_chances([1.80, 2.10]) == pytest.approx([0.5385, 0.4615], abs=1e-4)
    assert sum(no_vig_chances([1.50, 2.80])) == pytest.approx(1.0)


def test_the_bookmakers_margin():
    assert margin([1.91, 1.91]) == pytest.approx(0.0471, abs=1e-4)
    assert margin([2.0, 2.0]) == pytest.approx(0.0)


def test_american_odds_become_decimal_odds():
    assert american_to_decimal(150) == 2.50
    assert american_to_decimal(-200) == 1.50
    assert american_to_decimal(-110) == pytest.approx(1.9091, abs=1e-4)


def test_fair_price_and_the_reference_haircut():
    assert fair_price(0.40) == 2.50
    assert worse_price(2.00, 0.03) == 1.94
    assert worse_price(1.95, 0.0) == 1.95
    with pytest.raises(OddsError):
        worse_price(2.0, 1.5)
