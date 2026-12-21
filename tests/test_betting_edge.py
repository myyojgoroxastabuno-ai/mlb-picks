"""Edge and minimum odds, on the phase's worked examples (check them with a calculator)."""

from __future__ import annotations

from datetime import date

import pytest

from src.betting.edge import Offer, edge, is_strong, min_odds, price_to_use, shown_min_odds
from src.betting.odds import OddsError


def offer(**changes: object) -> Offer:
    values: dict[str, object] = {
        "game_id": "NYA202504010", "us_date": date(2025, 4, 1), "market": "moneyline", "side": "home",
        "chance": 0.53, "model_chance": 0.56, "market_chance": 0.51, "reference_price": 1.95, "worse_by": 0.03,
    }
    values.update(changes)
    return Offer(**values)  # type: ignore[arg-type]


def test_the_worked_edge_example() -> None:
    # 0.53 x 1.95 - 1 = 0.0335, a 3.35% edge
    assert edge(0.53, 1.95) == pytest.approx(0.0335)
    assert is_strong(edge(0.53, 1.95), 0.03)


def test_the_worked_minimum_odds_example_is_shown_rounded_up() -> None:
    # 1.03 / 0.53 = 1.9434 on a calculator; a book shows two decimals, and 1.94 would fall short
    assert min_odds(0.53, 0.03) == pytest.approx(1.9434, abs=1e-4)
    assert shown_min_odds(0.53, 0.03) == 1.95
    assert is_strong(edge(0.53, 1.95), 0.03)
    assert not is_strong(edge(0.53, 1.94), 0.03)  # 0.53 x 1.94 - 1 = 2.82%
    assert shown_min_odds(0.5, 0.03) == 2.06  # exactly 2.06 stays 2.06


def test_an_edge_of_exactly_three_percent_is_strong() -> None:
    assert edge(0.5, 2.06) == pytest.approx(0.03)
    assert is_strong(edge(0.5, 2.06), 0.03)  # even if the computer stores it as 0.029999999...
    assert not is_strong(edge(0.5, 2.05), 0.03)


def test_the_reference_price_is_made_three_percent_worse_until_my_book_price_comes() -> None:
    assert price_to_use(1.95, None, 0.03) == pytest.approx(1.8915)
    assert price_to_use(1.95, 2.02, 0.03) == 2.02  # my book's price wins
    assert price_to_use(None, None, 0.03) is None
    with pytest.raises(OddsError, match=r"1\.01 to 50"):
        price_to_use(1.95, 0.9, 0.03)


def test_bad_chances_and_prices_are_refused() -> None:
    with pytest.raises(OddsError, match="between 0 and 1"):
        edge(1.2, 1.95)
    with pytest.raises(OddsError, match="between 0 and 1"):
        min_odds(0.0, 0.03)
    with pytest.raises(OddsError, match=r"1\.01 to 50"):
        edge(0.5, 75)


def test_an_offer_uses_the_price_i_can_get() -> None:
    plain = offer()
    assert plain.price == pytest.approx(1.8915)
    assert plain.edge == pytest.approx(0.53 * 1.8915 - 1)
    assert not plain.strong(0.03)  # 0.53 at 1.8915 is only +0.25%
    assert plain.min_odds(0.03) == 1.95
    assert plain.blend_leans_here  # 0.53 against the market's 0.51
    typed = offer(book_price=2.0)
    assert typed.edge == pytest.approx(0.06) and typed.strong(0.03)
    assert offer(chance=0.50, market_chance=0.51).blend_leans_here is False


def test_clv_at_my_price_is_price_times_closing_chance_minus_one() -> None:
    assert offer().clv is None
    # bet at 2.00; the close says 52% -> 2.00 x 0.52 - 1 = +4%
    assert offer(book_price=2.0, close_chance=0.52).clv == pytest.approx(0.04)
