"""Tests for src/data/odds_history.py: odds math, the free 2025 set, links to our games and coverage."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.config import Config
from src.data import odds_history
from src.data.odds_history import (
    OddsError,
    american_to_decimal,
    fair_price,
    no_vig_chances,
    price_ok,
    read_free_set,
)
from src.data.tables import OddsLine
from src.data.teams import TeamNames
from src.db import Databases, open_databases
from tests.helpers import REPO, SAMPLES, game_row, save_games

SAMPLE = SAMPLES / "odds" / "free_2025_sample.csv"
NYA, BOS, SLN, CHN, TOR, BAL, LAN = 147, 111, 138, 112, 141, 110, 119


@pytest.fixture(scope="module")
def names() -> TeamNames:
    return TeamNames.load(REPO)


@pytest.fixture
def dbs(config: Config) -> Iterator[Databases]:
    databases = open_databases(config)
    yield databases
    databases.dispose()


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


@pytest.fixture
def season_2025(dbs: Databases) -> Databases:
    """Our 2025 games for the sample: note the Cubs-Cardinals game we list with St. Louis at home."""
    save_games(dbs.history, 2025, [
        game_row("NYA202504010", date(2025, 4, 1), away_team_id=BOS, home_team_id=NYA,
                 first_pitch_utc=utc("2025-04-01T23:05")),
        game_row("NYA202504020", date(2025, 4, 2), away_team_id=BOS, home_team_id=NYA),  # no odds for this one
        game_row("BOS202504051", date(2025, 4, 5), away_team_id=NYA, home_team_id=BOS, game_number=1,
                 first_pitch_utc=utc("2025-04-05T17:05")),
        game_row("BOS202504052", date(2025, 4, 5), away_team_id=NYA, home_team_id=BOS, game_number=2,
                 first_pitch_utc=utc("2025-04-05T17:10")),  # MLB's placeholder time for game 2
        game_row("SLN202504090", date(2025, 4, 9), away_team_id=CHN, home_team_id=SLN,
                 first_pitch_utc=utc("2025-04-10T00:05")),
        game_row("TOR202504110", date(2025, 4, 11), completed_us_date=date(2025, 4, 12), away_team_id=BAL,
                 home_team_id=TOR, first_pitch_utc=utc("2025-04-11T23:07")),
        game_row("NYA202504140", date(2025, 4, 14), away_team_id=BOS, home_team_id=NYA),
        game_row("TOR202510310", date(2025, 10, 31), away_team_id=LAN, home_team_id=TOR, game_type="W",
                 first_pitch_utc=utc("2025-11-01T00:08")),
    ])
    return dbs


def load_sample(dbs: Databases, names: TeamNames) -> tuple[odds_history.OddsRows, odds_history.LinkResult]:
    odds = read_free_set(SAMPLE, names)
    with Session(dbs.history) as session, session.begin():
        odds_history.save_rows(session, odds)
        link = odds_history.link_season(session, odds_history.FREE_SOURCE, 2025)
    return odds, link


def rows_for(dbs: Databases, game_id: str) -> list[OddsLine]:
    with Session(dbs.history) as session:
        rows = session.scalars(select(OddsLine).where(OddsLine.game_id == game_id)
                               .order_by(OddsLine.market, OddsLine.kind, OddsLine.outcome)).all()
        session.expunge_all()
    return list(rows)


# ---------------------------------------------------------------- odds math


def test_american_odds_become_decimal_odds() -> None:
    assert american_to_decimal(150) == 2.50
    assert american_to_decimal(-200) == 1.50
    assert american_to_decimal(100) == american_to_decimal(-100) == 2.00
    assert american_to_decimal(-110) == pytest.approx(1.9091, abs=1e-4)
    with pytest.raises(OddsError, match="don't exist"):
        american_to_decimal(50)


def test_chances_and_prices() -> None:
    assert fair_price(0.40) == 2.50
    assert no_vig_chances([1.91, 1.91]) == pytest.approx([0.5, 0.5])
    home, away = no_vig_chances([1.50, 2.70])  # 66.7% + 37.0%: the 3.7% margin comes out evenly
    assert home + away == pytest.approx(1.0) and home == pytest.approx(0.6429, abs=1e-4)
    assert price_ok(1.01) and price_ok(50.0) and not price_ok(1.0) and not price_ok(51.0) and not price_ok(None)
    with pytest.raises(OddsError):
        fair_price(1.2)


# ---------------------------------------------------------------- the free 2025 set


def test_the_free_set_becomes_consensus_rows_with_the_margin_taken_out(names: TeamNames) -> None:
    odds = read_free_set(SAMPLE, names)
    game = [row for row in odds.rows if row["event_id"] == "aaaa0001"]
    moneyline = {(r["kind"], r["outcome"]): r for r in game if r["market"] == "moneyline"}
    assert moneyline[("opening", "home")]["team_id"] == NYA
    assert moneyline[("opening", "home")]["price"] == pytest.approx(1 / 0.6045, abs=1e-4)
    assert moneyline[("opening", "away")]["price"] == pytest.approx(1 / 0.3955, abs=1e-4)
    assert moneyline[("closing", "away")]["team_id"] == BOS
    assert moneyline[("opening", "home")]["taken_at_utc"] is None  # the set doesn't say when it opened
    assert moneyline[("closing", "home")]["taken_at_utc"] == utc("2025-04-01T23:05")  # the close: first pitch
    totals = {(r["kind"], r["outcome"]): r for r in game if r["market"] == "total"}
    assert totals[("opening", "over")]["line"] == 8.5 and totals[("opening", "over")]["price"] is None
    assert totals[("closing", "over")]["line"] == 9.0
    assert totals[("closing", "over")]["price"] == pytest.approx(1 / 0.4778, abs=1e-4)
    assert {r["book"] for r in odds.rows} == {"consensus"} and all(r["fair"] for r in odds.rows)
    assert game[0]["books"] == 16


def test_the_free_set_notes_what_it_leaves_out(names: TeamNames) -> None:
    odds = read_free_set(SAMPLE, names)
    notes = "\n".join(odds.notes)
    assert "aaaa0006 (Boston Red Sox at Springfield Isotopes, 2025-04-13) left out" in notes
    assert "aaaa0007: opening moneyline chance '1.3' left out" in notes
    assert "aaaa0005: closing total '' left out" in notes
    assert odds.events() == 7


def test_a_changed_file_layout_is_refused(tmp_path, names: TeamNames) -> None:
    path = tmp_path / "odds.csv"
    path.write_text("game_id,date_et\nx,2025-04-01\n", encoding="utf-8")
    with pytest.raises(OddsError, match="layout changed"):
        read_free_set(path, names)


# ---------------------------------------------------------------- links and coverage


def test_every_odds_row_links_to_its_game(season_2025: Databases, names: TeamNames) -> None:
    _, link = load_sample(season_2025, names)
    assert link.summary() == "7 of 7 free_2025 games linked"
    assert {r.event_id for r in rows_for(season_2025, "NYA202504010")} == {"aaaa0001"}
    # a doubleheader pairs up by start time, even when MLB's time for game 2 is a placeholder
    assert {r.event_id for r in rows_for(season_2025, "BOS202504051")} == {"aaaa0002"}
    assert {r.event_id for r in rows_for(season_2025, "BOS202504052")} == {"aaaa0003"}
    # the source lists the Cubs at home and we list the Cardinals: the team on each price still reads right
    cardinals = {r.kind: r for r in rows_for(season_2025, "SLN202504090") if r.market == "moneyline"
                 and r.team_id == SLN}
    assert {r.outcome for r in cardinals.values()} == {"away"}  # away in the source's listing
    assert cardinals["opening"].price == pytest.approx(1 / 0.45, abs=1e-4)  # the Cubs' opening chance was 0.55
    # a suspended game the source files under the day it ended
    assert {r.event_id for r in rows_for(season_2025, "TOR202504110")} == {"aaaa0005"}
    assert any("matched TOR202504110 (the day it ended)" in note for note in link.notes)


def test_a_source_game_that_matches_nothing_is_noted(season_2025: Databases, names: TeamNames) -> None:
    odds = read_free_set(SAMPLE, names)
    odds.rows = [{**row, "us_date": date(2025, 6, 1)} if row["event_id"] == "aaaa0001" else row for row in odds.rows]
    with Session(season_2025.history) as session, session.begin():
        odds_history.save_rows(session, odds)
        link = odds_history.link_season(session, odds_history.FREE_SOURCE, 2025)
    assert link.linked == 6
    assert any("Boston Red Sox at New York Yankees on 2025-06-01 (source game aaaa0001) matches none" in note
               for note in link.notes)


def test_coverage_counts_regular_season_games_with_both_sides_priced(
    season_2025: Databases, names: TeamNames
) -> None:
    load_sample(season_2025, names)
    with Session(season_2025.history) as session:
        (cov,) = odds_history.coverage(session, [2025])
    assert cov.games == 7  # the World Series game isn't counted
    assert cov.counts[("moneyline", "opening")] == 5  # aaaa0007's opening chance was impossible
    assert cov.counts[("moneyline", "closing")] == 6
    assert ("total", "opening") not in cov.counts and cov.lines[("total", "opening")] == 6  # lines, no prices
    assert cov.counts[("total", "closing")] == 5  # aaaa0005 had no closing total
    table = "\n".join(odds_history.render_coverage([cov]))
    assert "| 2025 | 7 | 5 (71%) from the opening | line only: 6 (86%) from the opening | 6 (86%) | 5 (71%) |" in table


def test_a_season_without_odds_shows_it_waits_for_the_paid_month(dbs: Databases) -> None:
    save_games(dbs.history, 2024, [game_row("NYA202404010", date(2024, 4, 1))])
    with Session(dbs.history) as session:
        rows = odds_history.coverage(session, [2024])
    table = "\n".join(odds_history.render_coverage(rows, waiting=[2024]))
    assert "| 2024 | 1 | none (paid month not bought) | none (paid month not bought) | none | none |" in table


def test_impossible_stored_prices_are_listed(season_2025: Databases, names: TeamNames) -> None:
    load_sample(season_2025, names)
    with Session(season_2025.history) as session, session.begin():
        session.add(OddsLine(source="odds_api", event_id="e1", season=2025, us_date=date(2025, 4, 1),
                             home_team="A", away_team="B", market="moneyline", outcome="home", book="pinnacle",
                             price=0.95, fair=False, kind="3pm"))
    with Session(season_2025.history) as session:
        assert odds_history.odd_prices(session) == ["odds_api game e1, pinnacle: price 0.95"]


def test_a_suspended_game_finished_before_the_days_own_game_matches_the_right_one() -> None:
    from src.data.odds_history import _Event, _Ours, match_events

    pair = frozenset((114, 142))
    ours = [
        _Ours("MIN202505190", date(2025, 5, 19), date(2025, 5, 21), 0, utc("2025-05-19T23:40"), pair),  # suspended
        _Ours("MIN202505210", date(2025, 5, 21), None, 0, utc("2025-05-21T19:55"), pair),
    ]
    # The source lists the suspended game on the day it ended, at the time it resumed, before that day's game
    events = [
        _Event("resumed", date(2025, 5, 21), utc("2025-05-21T17:10"), pair, "CLE at MIN"),
        _Event("regular", date(2025, 5, 21), utc("2025-05-21T19:10"), pair, "CLE at MIN"),
    ]
    links, notes = match_events(events, ours)
    assert links == {"resumed": "MIN202505190", "regular": "MIN202505210"}
    assert notes == ["CLE at MIN on 2025-05-21 matched MIN202505190 (the day it ended)"]


def test_market_chances_come_from_the_opening_until_there_are_3_pm_prices(
    season_2025: Databases, names: TeamNames
) -> None:
    load_sample(season_2025, names)
    with Session(season_2025.history) as session:
        three = odds_history.market_home_chances(session, [2025])
        close = odds_history.market_home_chances(session, [2025], "closing")
    assert three["NYA202504010"] == pytest.approx(0.6045, abs=1e-3)
    assert close["NYA202504010"] == pytest.approx(0.5699, abs=1e-3)
    # the source lists the Cubs at home; our home team is St. Louis, so its chance is 1 - 0.55
    assert three["SLN202504090"] == pytest.approx(0.45, abs=1e-3)
    assert "NYA202504020" not in three  # no odds for that game


def test_market_chances_take_the_middle_bookmaker_without_its_margin(dbs: Databases) -> None:
    save_games(dbs.history, 2024, [game_row("NYA202404010", date(2024, 4, 1), away_team_id=BOS,
                                            home_team_id=NYA)])
    rows = []
    for book, home, away in (("pinnacle", 1.80, 2.10), ("draftkings", 1.70, 2.20), ("fanduel", 1.90, 1.95)):
        for team, price in ((NYA, home), (BOS, away)):
            rows.append(OddsLine(source="odds_api", event_id="e1", season=2024, us_date=date(2024, 4, 1),
                                 home_team="New York Yankees", away_team="Boston Red Sox", game_id="NYA202404010",
                                 market="moneyline", outcome="home" if team == NYA else "away", team_id=team,
                                 book=book, price=price, fair=False, kind="3pm"))
    with Session(dbs.history) as session, session.begin():
        session.add_all(rows)
    with Session(dbs.history) as session:
        chance = odds_history.market_home_chances(session, [2024])["NYA202404010"]
        assert odds_history.market_home_chances(session, [2024], "closing") == {}
    each = sorted((1 / h) / (1 / h + 1 / a) for h, a in ((1.80, 2.10), (1.70, 2.20), (1.90, 1.95)))
    assert chance == pytest.approx(each[1])
    with pytest.raises(odds_history.OddsError, match="3pm or closing"):
        odds_history.market_home_chances(Session(dbs.history), [2024], "noon")


def test_market_prices_take_each_sides_middle_bookmaker_with_its_margin(dbs: Databases) -> None:
    save_games(dbs.history, 2024, [game_row("NYA202404010", date(2024, 4, 1), away_team_id=BOS,
                                            home_team_id=NYA)])
    rows = []
    for book, home, away in (("pinnacle", 1.80, 2.10), ("draftkings", 1.70, 2.20), ("fanduel", 1.90, 1.95),
                             ("betmgm", 1.85, 2.00)):
        for team, price in ((NYA, home), (BOS, away)):
            rows.append(OddsLine(source="odds_api", event_id="e1", season=2024, us_date=date(2024, 4, 1),
                                 home_team="New York Yankees", away_team="Boston Red Sox", game_id="NYA202404010",
                                 market="moneyline", outcome="home" if team == NYA else "away", team_id=team,
                                 book=book, price=price, fair=False, kind="3pm"))
    with Session(dbs.history) as session, session.begin():
        session.add_all(rows)
    with Session(dbs.history) as session:
        prices = odds_history.market_prices(session, [2024])
        assert odds_history.market_prices(session, [2024], "closing") == {}
        with pytest.raises(odds_history.OddsError, match="3pm or closing"):
            odds_history.market_prices(session, [2024], "noon")
    # four books: the middle two are averaged, and each price keeps its book's margin
    assert prices["NYA202404010"]["home"] == pytest.approx((1.80 + 1.85) / 2)
    assert prices["NYA202404010"]["away"] == pytest.approx((2.00 + 2.10) / 2)


def test_market_prices_in_2025_are_the_free_sets_fair_opening_prices(
    season_2025: Databases, names: TeamNames,
) -> None:
    load_sample(season_2025, names)
    with Session(season_2025.history) as session:
        prices = odds_history.market_prices(session, [2025])
        chances = odds_history.market_home_chances(session, [2025])
    # the free set has no margin, so 1 / home price + 1 / away price is exactly 1
    yankees = prices["NYA202504010"]
    assert 1 / yankees["home"] == pytest.approx(chances["NYA202504010"], abs=1e-4)
    assert 1 / yankees["home"] + 1 / yankees["away"] == pytest.approx(1.0, abs=1e-4)
    assert 1 / prices["SLN202504090"]["home"] == pytest.approx(0.45, abs=1e-3)
