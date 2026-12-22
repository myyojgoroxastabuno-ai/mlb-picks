"""Tests for src/pipeline/bet_log.py: logging my bets, skips and notes, with their warnings."""

from __future__ import annotations

import json

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

import manage
from src.db import open_databases
from src.model.registry import Registry
from src.pipeline.bet_log import BetLogError, bad_odds, log_note, log_placed, log_skip
from src.pipeline.book_price import log_book_price
from src.pipeline.daily import run_daily
from src.pipeline.ledger import add_event
from src.pipeline.sources import Job
from src.pipeline.tables import CANCELLED, DROPPED, PICK, PLACED, PRICE_CHECK, SKIPPED, Bet, BookPrice, Note, Pick
from tests.pipeline_helpers import (
    REPLAY_DAY,
    FakeSources,
    constant,
    replay_world,
    slate_game,
    us_day,
    utc,
    write_constant_model,
)

DAY = us_day(REPLAY_DAY)  # Mon 15 Jun 2026
AT = utc("2026-06-15T08:00")  # 4 PM Manila, before any first pitch
GAMES = [slate_game("NYA202606150", "2026-06-15T23:05"),
         slate_game("ATL202606150", "2026-06-15T23:20", away=121, home=144)]


@pytest.fixture
def job(project, config):
    """After the 3 PM job: pick 1 is NYA (blended 55.4%, needs 1.86), price check 2 is ATL (63.7%, needs 1.62)."""
    write_constant_model(project, config.settings)
    dbs = open_databases(config)
    the_job = Job(config, project, dbs, Registry.load(project),
                  FakeSources(list(GAMES), {"NYA202606150": 0.50, "ATL202606150": 0.62}))
    run_daily(the_job, DAY, utc("2026-06-15T07:00"), predict=constant(0.65))
    yield the_job
    dbs.dispose()


def pick(job, number: int) -> Pick:
    with Session(job.dbs.live) as session:
        return session.scalars(select(Pick).where(Pick.number == number)).one()


def rows(job, table) -> list:
    with Session(job.dbs.live) as session:
        return list(session.scalars(select(table).order_by(table.id)))


def change(job, number: int, **values) -> None:
    with Session(job.dbs.live) as session, session.begin():
        row = session.get(Pick, pick(job, number).id)
        for name, value in values.items():
            setattr(row, name, value)


def test_the_fixture_has_one_pick_and_one_price_check(job):
    one, two = pick(job, 1), pick(job, 2)
    assert (one.kind, one.stake, one.min_odds) == (PICK, 100, 1.86)
    assert (two.kind, two.stake, two.min_odds) == (PRICE_CHECK, 0, 1.62)


def test_a_bet_is_logged_and_its_price_counts_as_my_books_once(job):
    logged = log_placed(job, DAY, 1, 1.95, 100, AT)
    label = pick(job, 1).label
    assert logged.text == f"Logged: 100 PHP on pick 1 ({label}) at 1.95, above the 1.86 minimum. Logged for CLV."
    assert logged.warnings == []
    bet = rows(job, Bet)[0]
    assert (bet.action, bet.price, bet.stake, bet.warnings, bet.logged_at) == (PLACED, 1.95, 100, None, AT)
    assert [(p.price, p.pick_id) for p in rows(job, BookPrice)] == [(1.95, pick(job, 1).id)]
    again = log_placed(job, DAY, 1, 2.00, 100, AT)  # a second bet on the same pick
    assert "Logged for CLV" not in again.text and len(rows(job, BookPrice)) == 1
    assert again.warnings == ["Warning: the suggested stake is 100 PHP and your bets on it now add up to 200. A bigger "
                              "stake doesn't add edge; it only makes the swings bigger."]
    assert json.loads(rows(job, Bet)[1].warnings) == again.warnings


def test_a_price_sent_with_odds_first_is_not_logged_again(job):
    log_book_price(job, DAY, 1, 1.92, AT)
    logged = log_placed(job, DAY, 1, 1.95, 100, AT)
    assert "Logged for CLV" not in logged.text and [p.price for p in rows(job, BookPrice)] == [1.92]


def test_a_price_check_bet_at_a_good_price_makes_it_a_strong_pick(job):
    logged = log_placed(job, DAY, 2, 1.70, 100, AT)
    assert logged.text.endswith("at 1.70, above the 1.62 minimum. It's now a strong pick. Logged for CLV.")
    assert logged.warnings == [] and (pick(job, 2).kind, pick(job, 2).stake) == (PICK, 100)


def test_a_price_check_that_stays_one_warns(job):
    with Session(job.dbs.live) as session, session.begin():
        add_event(session, "pause", utc("2026-06-15T07:30"), "exams week")
    logged = log_placed(job, DAY, 2, 1.70, 100, AT)
    assert pick(job, 2).kind == PRICE_CHECK  # paused: no promotion
    assert logged.warnings == [
        "Warning: pick 2 is a price check, not a strong pick, so the plan didn't suggest this bet.",
        "Warning: you logged a bet while picks are paused: you paused picks (exams week).",
    ]


def test_a_bet_below_the_minimum_warns_once_and_drops_the_pick(job):
    logged = log_placed(job, DAY, 1, 1.80, 100, AT)
    assert pick(job, 1).state == DROPPED  # judged as /odds would: not worth a bet
    assert logged.text.splitlines()[0].endswith(" at 1.80. Logged for CLV.")
    at_180 = pick(job, 1).chance * 1.80 - 1
    assert logged.warnings == [f"Warning: that's below 1.86, the lowest odds worth taking. At 1.80 the edge is "
                               f"{at_180:+.1%}, under the 3% a pick needs."]  # no second warning that it was dropped
    again = log_placed(job, DAY, 1, 1.90, 100, utc("2026-06-15T23:30"))  # after first pitch: no new book price
    assert "Logged for CLV" not in again.text
    assert again.warnings == [
        "Warning: the suggested stake is 100 PHP and your bets on it now add up to 200. A bigger stake doesn't add "
        "edge; it only makes the swings bigger.",
        "Warning: pick 1 was dropped: your book's price was below the lowest odds worth taking, so the plan didn't "
        "suggest this bet.",
    ]


def test_after_first_pitch_a_bet_is_still_logged_but_its_price_is_not_a_book_price(job):
    logged = log_placed(job, DAY, 1, 1.95, 100, utc("2026-06-15T23:30"))
    assert logged.text.endswith("above the 1.86 minimum.") and rows(job, BookPrice) == []
    assert len(rows(job, Bet)) == 1


def test_cancelled_and_graded_picks_take_no_bets_or_skips(job):
    change(job, 1, state=CANCELLED, state_note="postponed (rain)")
    with pytest.raises(BetLogError, match=r"was cancelled \(postponed \(rain\)\), so there's no bet to log"):
        log_placed(job, DAY, 1, 1.95, 100, AT)
    with pytest.raises(BetLogError, match="no skip to log"):
        log_skip(job, DAY, 1, "rain", AT)
    change(job, 2, outcome="win")
    with pytest.raises(BetLogError, match=r"already graded \(win\)\. Log a bet before the results come in"):
        log_placed(job, DAY, 2, 1.70, 100, AT)
    assert rows(job, Bet) == []


def test_bad_numbers_get_a_plain_answer(job):
    with pytest.raises(BetLogError, match=r"There's no number 9 for Mon 15 Jun: the numbers are 1 to 2\."):
        log_placed(job, DAY, 9, 1.95, 100, AT)
    with pytest.raises(BetLogError, match=r"\+150 looks like American odds: that's 2\.50 in decimal"):
        log_placed(job, DAY, 1, 150, 100, AT)
    for stake in (0, -100, 100.5):
        with pytest.raises(BetLogError, match="A stake is a whole number of pesos"):
            log_placed(job, DAY, 1, 1.95, stake, AT)
    with pytest.raises(BetLogError, match="that day has no picks or price checks"):
        log_note(job, us_day("2026-06-14"), 1, "hello", AT)
    assert rows(job, Bet) == [] and rows(job, Note) == []


def test_bad_odds_texts():
    assert bad_odds(0.5) == "Odds must be decimal, from 1.01 to 50, like 2.50."
    assert bad_odds(-150).endswith("-150 looks like American odds: that's 1.67 in decimal.")


def test_a_skip_is_logged_and_a_later_bet_replaces_it(job):
    logged = log_skip(job, DAY, 1, "  price   too low. ", AT)
    label = pick(job, 1).label
    assert logged.text == (f"Logged: you skipped pick 1 ({label}): price too low. It's still graded on paper, so we "
                           "can see later whether your skips helped.")
    assert [(b.action, b.reason) for b in rows(job, Bet)] == [(SKIPPED, "price too low.")]
    assert log_placed(job, DAY, 1, 1.95, 100, AT).text.endswith("This replaces your skip.")
    with pytest.raises(BetLogError, match=r"You logged a bet on pick 1 \(100 PHP at 1\.95\), so it can't be skipped"):
        log_skip(job, DAY, 1, "changed my mind", AT)
    with pytest.raises(BetLogError, match="A skip needs a reason"):
        log_skip(job, DAY, 2, "   ", AT)


def test_skipping_a_price_check_says_less(job):
    logged = log_skip(job, DAY, 2, "my book doesn't list it", AT)
    assert logged.text == f"Logged: you skipped pick 2 ({pick(job, 2).label}): my book doesn't list it."


def test_notes_are_saved_any_time(job):
    change(job, 1, outcome="loss")
    logged = log_note(job, DAY, 1, "ArenaPlus only had 3.00", AT)
    assert logged.text == f"Note saved on pick 1 ({pick(job, 1).label})."
    assert [(n.text, n.pick_id) for n in rows(job, Note)] == [("ArenaPlus only had 3.00", pick(job, 1).id)]
    with pytest.raises(BetLogError, match="A note needs some text"):
        log_note(job, DAY, 1, "", AT)


def test_the_daily_cap_and_a_big_stake_warn_from_the_database(job):
    logged = log_placed(job, DAY, 1, 1.95, 700, AT)
    assert logged.warnings == [
        "Warning: the suggested stake is 100 PHP and you bet 700. A bigger stake doesn't add edge; it only makes the "
        "swings bigger.",
        "Warning: your stakes for Mon 15 Jun are now 700 PHP, above the daily cap of 600 PHP (6% of the bankroll).",
    ]


def test_chasing_after_a_graded_loss_warns_from_the_database(job):
    log_placed(job, DAY, 1, 1.95, 100, AT)
    change(job, 1, outcome="loss", profit=-100.0, settled_at=utc("2026-06-16T06:00"))
    logged = log_placed(job, DAY, 2, 1.70, 200, utc("2026-06-16T06:30"))  # game 2 has started: no promotion
    label = pick(job, 1).label
    assert logged.warnings == [
        "Warning: pick 2 is a price check, not a strong pick, so the plan didn't suggest this bet.",
        f"Warning: you raised your stake to 200 PHP right after a loss ({label}, 100 PHP). That's chasing. The plan's "
        "stake stays 100 PHP.",
    ]


def test_the_placed_skip_and_note_commands_on_a_replayed_day(project, config, monkeypatch, capsys):
    replay_world(project, config)
    monkeypatch.setattr(manage, "ROOT", project)
    assert manage.main(["daily", "--date", REPLAY_DAY]) == 0
    capsys.readouterr()
    assert manage.main(["placed", "1", "3.10", "100", "--date", REPLAY_DAY]) == 0
    assert "Logged: 100 PHP on pick 1 (" in capsys.readouterr().out
    assert manage.main(["skip", "2", "price", "too", "low", "--date", REPLAY_DAY]) == 0
    assert "): price too low." in capsys.readouterr().out
    assert manage.main(["note", "1", "ArenaPlus", "had", "3.10", "--date", REPLAY_DAY]) == 0
    assert "Note saved on pick 1 (" in capsys.readouterr().out
    assert manage.main(["placed", "9", "2.10", "100", "--date", REPLAY_DAY]) == 1
    assert "There's no number 9 for Mon 15 Jun" in capsys.readouterr().err
    dbs = open_databases(config, replay=True)
    try:
        with Session(dbs.live) as session:
            assert [(b.action, b.stake) for b in session.scalars(select(Bet).order_by(Bet.id))] == [(PLACED, 100),
                                                                                                  (SKIPPED, None)]
            assert len(list(session.scalars(select(Note)))) == 1
    finally:
        dbs.dispose()
