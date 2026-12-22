"""Tests for src/bot/messages.py: the 3 PM message, as approved in the mock-ups, from views and from a real run."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import Session

from src.bot.messages import (
    REPLAY_LINE,
    DayView,
    PickView,
    ResultLine,
    ResultsDay,
    ResultsView,
    TodayItem,
    UpdateView,
    confidence,
    daily_message,
    daily_text,
    data_gap,
    failed_text,
    gate_text,
    mlb_reason,
    paper_test_line,
    quote_books,
    results_text,
    shorten,
    stats_text,
    stop_text,
    tidy_reason,
    titles,
    today_text,
    update_text,
    weekly_text,
    why_no_picks,
)
from src.data.teams import TeamCodes
from src.db import open_databases
from src.model.metrics import Range
from src.model.registry import Registry
from src.pipeline.daily import run_daily
from src.pipeline.ledger import add_event
from src.pipeline.sources import Job
from src.pipeline.tables import DayRun, LiveGame, Parlay, Pick
from src.pipeline.weekly import Extreme, Week
from tests.pipeline_helpers import (
    REPLAY_DAY,
    FakeSources,
    constant,
    slate_game,
    us_day,
    utc,
    with_static,
    write_constant_model,
)

DAY = date(2025, 7, 2)  # Wed 2 Jul


def pick(number: int, title: str, short: str, **values) -> PickView:
    """A strong pick like the mock-up's first one, with any field changed."""
    base = dict(number=number, kind="pick", market="moneyline", title=title, short=short,
                first_pitch=utc("2025-07-03T00:40"), reference_price=3.17, min_odds=2.98, model_chance=0.33,
                market_chance=0.32, chance=0.35, edge=0.066, price=3.08, stake=100, books=9, confidence="Medium",
                reasons=["Gomber walked 6% of batters this season (Brown: 8%).",
                         "The Rockies' bullpen faced 46 batters in the last 3 days (Astros: 25)."])
    base.update(values)
    return PickView(**base)


def check(number: int, title: str, min_odds: float, edge: float) -> PickView:
    return PickView(number, "price_check", "moneyline", title, title.split(" to ")[0], utc("2025-07-02T23:07"),
                    min_odds - 0.1, min_odds, 0.5, 0.47, 0.49, edge, min_odds - 0.15, 0)


def mock_day(**values) -> DayView:
    """The mock-up's 2 July: 3 strong picks, 3 price checks and a parlay."""
    base = dict(day=DAY, status="picks", games=15, on_time=True, bankroll=10678.0,
                test_line="Paper test, week 4 of 8.", min_edge=0.03,
                picks=[pick(1, "Rockies to win vs Astros", "Rockies"),
                       pick(2, "Nationals to win vs Tigers, game 2", "Nationals game 2", reference_price=2.38,
                            min_odds=2.24, model_chance=0.50, market_chance=0.42, chance=0.46, edge=0.065,
                            price=2.31, first_pitch=utc("2025-07-02T22:45"), reasons=["Gore's starts rate 57."]),
                       pick(3, "Nationals to win vs Tigers, game 1", "Nationals game 1", confidence="Low",
                            gap="an opener starts", reasons=[])],
                checks=[check(4, "Blue Jays to win vs Yankees", 2.08, 0.01),
                        check(5, "Pirates to win vs Cardinals", 2.14, 0.02),
                        check(6, "Phillies to win vs Padres, game 1", 2.01, 0.015)],
                parlay=(["Rockies", "Nationals game 2", "Nationals game 1"], 16.88, 100))
    base.update(values)
    return DayView(**base)


# ---------------------------------------------------------------- the text


def test_a_day_with_picks_reads_like_the_approved_mock_up():
    text = daily_text(mock_day())
    assert text is not None
    blocks = text.split("\n\n")
    assert blocks[0] == ("MLB for Wed 2 Jul (US date): 3 strong picks, 3 price checks\n"
                         "Bankroll 10,678 PHP. Paper test, week 4 of 8.")
    assert blocks[1] == "STRONG PICKS"
    assert blocks[2] == ("1) Rockies to win vs Astros (moneyline)\n"
                         "   First pitch 8:40 AM Thu 3 Jul, Manila.\n"
                         "   Reference 3.17 (middle price of 9 books).\n"
                         "   Bet only at 2.98 or better.\n"
                         "   Model 33%, market 32%, blend 35%. Edge 6.6% at 3.08.\n"
                         "   Confidence: Medium. Stake 100 PHP.\n"
                         "   Why: Gomber walked 6% of batters this season (Brown: 8%).\n"
                         "        The Rockies' bullpen faced 46 batters in the last 3 days (Astros: 25).")
    assert "   Confidence: Low (an opener starts). Stake 100 PHP." in blocks[4]
    assert "Why" not in blocks[4]  # no reasons saved: no empty "Why:" line
    assert blocks[5] == ("PRICE CHECKS (worth a bet only at these odds or better)\n"
                         "4) Blue Jays to win vs Yankees: 2.08. Reply /odds 4 <your price>\n"
                         "5) Pirates to win vs Cardinals: 2.14. Reply /odds 5 <your price>\n"
                         "6) Phillies to win vs Padres, game 1: 2.01. Reply /odds 6 <your price>")
    assert blocks[6] == ("PARLAY (tracked separately)\nRockies + Nationals game 2 + Nationals game 1 at 16.88.\n"
                         "Stake 100 PHP.")
    assert blocks[7] == "After you bet, reply: /placed 1 <your price> 100\nNot betting one? /skip 1 <reason>"
    assert len(blocks) == 8


def test_one_pick_without_price_checks_or_parlay():
    text = daily_text(mock_day(picks=[pick(1, "Rockies to win vs Astros", "Rockies")], checks=[], parlay=None))
    assert text.startswith("MLB for Wed 2 Jul (US date): 1 strong pick\n")
    assert "PRICE CHECKS" not in text and "PARLAY" not in text
    assert text.endswith("/skip 1 <reason>")


def test_my_books_price_and_a_short_reference():
    text = daily_text(mock_day(picks=[pick(1, "Rockies to win vs Astros", "Rockies", book_price=3.25, price=3.25,
                                           edge=0.1375, books=1)], checks=[], parlay=None))
    assert "Reference 3.17 (1 book)." in text and "Edge 13.8% at your book's 3.25." in text
    unknown = daily_text(mock_day(picks=[pick(1, "Rockies to win vs Astros", "Rockies", books=None)], checks=[]))
    assert "   Reference 3.17.\n" in unknown


def test_a_doubleheaders_second_game_without_a_time_says_so():
    text = daily_text(mock_day(picks=[pick(1, "Rockies to win vs Astros, game 2", "Rockies game 2",
                                           time_tbd=True)], checks=[], parlay=None))
    assert "First pitch after game 1 ends (no set time)." in text
    unset = daily_text(mock_day(picks=[pick(1, "Rockies to win vs Astros", "Rockies", first_pitch=None)]))
    assert "First pitch time not set yet." in unset


def test_no_strong_picks_names_the_closest_and_lists_the_price_checks():
    text = daily_text(mock_day(picks=[], parlay=None))
    assert text.split("\n\n")[0] == (
        "MLB for Wed 2 Jul (US date): no strong picks, 3 price checks\n"
        "Skipping is part of the plan. Bankroll 10,678 PHP. Paper test, week 4 of 8.\n"
        "15 games looked at. The closest was Pirates to win vs Cardinals, edge 2.0% (a pick needs 3%).")
    assert "PRICE CHECKS" in text and "/placed" not in text and "STRONG PICKS" not in text


def test_neither_picks_nor_price_checks():
    text = daily_text(mock_day(picks=[], checks=[], parlay=None, games=1))
    assert text == ("MLB for Wed 2 Jul (US date): no strong picks today\n"
                    "Skipping is part of the plan. Bankroll 10,678 PHP. Paper test, week 4 of 8.\n"
                    "1 game looked at, and none came close to the 3% edge a pick needs.")


def test_a_paused_or_blocked_day_says_why_and_nothing_else():
    text = daily_text(mock_day(status="paused", picks=[], checks=[], parlay=None,
                               why_not="Why: you paused picks (exams week). Shadow leans are still logged."))
    assert text == ("MLB for Wed 2 Jul (US date): no picks today\n"
                    "Why: you paused picks (exams week). Shadow leans are still logged.\n"
                    "Bankroll 10,678 PHP. Paper test, week 4 of 8.")


def test_no_games_sends_nothing_and_a_late_run_or_a_replay_says_so():
    assert daily_text(mock_day(status="no_games", picks=[], checks=[], parlay=None, games=0)) is None
    late = daily_text(mock_day(on_time=False))
    assert late.split("\n")[2] == "(Made after the 3:30 PM deadline.)"
    replay = daily_text(mock_day(replay=True))
    assert replay.split("\n")[0] == REPLAY_LINE


# ---------------------------------------------------------------- the parts


def test_why_no_picks_reads_the_runs_notes():
    def run(status, note=None, model="ml-1"):
        return DayRun(us_date=DAY, status=status, note=note, model_version=model)

    paused = why_no_picks(run("paused", "Some game left out: x\nPicks are paused: 5 losses in a row; picks are "
                                        "paused until you finish the self-review"))
    assert paused == ("Why: 5 losses in a row; picks are paused until you finish the self-review. Shadow leans are "
                      "still logged for the go-live gate.")
    broken = why_no_picks(run("blocked", "moneyline picks are off: odds: it didn't answer"))
    assert broken.startswith("Why: a data source needs a look (odds: it didn't answer).")
    assert why_no_picks(run("blocked", None, model=None)).startswith("Why: there's no saved model")
    no_odds = why_no_picks(run("blocked", "No odds: The Odds API didn't answer (timeout)"))
    assert no_odds.startswith("Why: no 3 PM odds (The Odds API didn't answer (timeout)).")
    assert why_no_picks(run("blocked")).startswith("Why: the 3 PM odds had none of today's games")
    assert why_no_picks(run("picks")) is None and why_no_picks(run("no_picks")) is None


def test_confidence_comes_from_the_edge_and_the_data(config):
    settings = config.settings
    full = {"away_sp_little_data": 0.0, "home_sp_little_data": 0.0, "season_day": 80.0, "neutral_site": 0.0}
    assert confidence(0.03, full, "moneyline", False, settings) == ("Low", None)
    assert confidence(0.05, full, "moneyline", False, settings) == ("Medium", None)
    assert confidence(0.0799, full, "moneyline", False, settings) == ("Medium", None)
    assert confidence(0.08, full, "moneyline", False, settings) == ("High", None)
    gap = {**full, "home_sp_little_data": 1.0}
    assert confidence(0.12, gap, "moneyline", False, settings) == ("Low", "little data on a starter")


def test_each_data_gap(config):
    settings = config.settings
    assert data_gap(None, "moneyline", True, settings) == "its inputs weren't saved"
    assert data_gap({"away_sp_opener": 1.0}, "moneyline", True, settings) == "an opener starts"
    assert data_gap({"neutral_site": 1.0}, "moneyline", True, settings) == "a neutral-site game"
    assert data_gap({"season_day": 9.0}, "moneyline", True, settings) == "early in the season"
    assert data_gap({"season_day": 10.0}, "moneyline", True, settings) is None
    assert data_gap({"season_day": 50.0}, "total", False, settings) == "no weather forecast"
    assert data_gap({"season_day": 50.0, "park_dome": 1.0}, "total", False, settings) is None  # a dome needs none
    assert data_gap({"season_day": 50.0}, "total", True, settings) is None
    assert data_gap({"season_day": 50.0}, "moneyline", False, settings) is None  # moneyline doesn't use weather


def test_where_the_paper_test_is():
    def settings(start="", weeks=8, mode="paper"):
        return SimpleNamespace(project=SimpleNamespace(mode=mode),
                               paper_test=SimpleNamespace(start_date=start, weeks=weeks))

    assert paper_test_line(settings(), DAY) == "Paper test not started yet."
    assert paper_test_line(settings("2025-06-11"), DAY) == "Paper test, week 4 of 8."
    assert paper_test_line(settings("2025-07-02"), DAY) == "Paper test, week 1 of 8."
    assert paper_test_line(settings("2025-07-03"), DAY) == "Paper test starts Thu 3 Jul."
    assert paper_test_line(settings("2025-04-01"), DAY).startswith("The 8-week paper test is over")
    assert paper_test_line(settings(mode="live"), DAY) == "Real money: the go-live gate passed."
    assert paper_test_line(settings("2025-06-11"), DAY, replay=True) == "Replays keep their own bankroll."


def test_titles_use_short_names_and_name_a_doubleheaders_game():
    game = LiveGame(away_team_id=117, home_team_id=115, season=2025, game_number=0)
    names = {"away": "Astros", "home": "Rockies"}

    def a(side, market="moneyline", line=None):
        return Pick(label="saved label", market=market, side=side, line=line)

    assert titles(a("home"), game, names) == ("Rockies to win vs Astros", "Rockies")
    assert titles(a("away"), game, names) == ("Astros to win at Rockies", "Astros")
    game.game_number = 2
    assert titles(a("home"), game, names) == ("Rockies to win vs Astros, game 2", "Rockies game 2")
    assert titles(a("over", "total", 11.5), game, names) == ("Over 11.5 runs, Astros at Rockies, game 2",
                                                            "Over 11.5 Astros-Rockies game 2")
    assert titles(a("home"), None, names) == ("saved label", "saved label")
    assert titles(a("home"), game, {}) == ("saved label", "saved label")


def test_reasons_get_short_names_and_a_full_stop():
    swaps = [("Houston Astros", "Astros"), ("Colorado Rockies", "Rockies")]
    assert tidy_reason("Colorado Rockies' bullpen faced 46 batters (Houston Astros: 25)", swaps) == (
        "The Rockies' bullpen faced 46 batters (Astros: 25).")
    assert tidy_reason("Gomber walked 6% of batters this season (Brown: 8%).", swaps) == (
        "Gomber walked 6% of batters this season (Brown: 8%).")
    assert tidy_reason("  The model gives Athletics 60%  ", [("Athletics", "Athletics")]) == (
        "The model gives Athletics 60%.")


def test_the_reference_book_count_comes_from_the_snapshot():
    odds = json.dumps({"quotes": [{"market": "total", "books": 4}, {"market": "moneyline", "books": 9}]})
    assert quote_books(odds, "moneyline") == 9 and quote_books(odds, "total") == 4
    assert quote_books("not json", "moneyline") is None and quote_books(None, "moneyline") is None


# ---------------------------------------------------------------- from a real (made-up) run


@pytest.fixture
def job(project, config):
    with_static(project)
    write_constant_model(project, config.settings)
    dbs = open_databases(config)
    yield lambda sources: Job(config, project, dbs, Registry.load(project), sources)
    dbs.dispose()


GAMES = [slate_game("NYA202606150", "2026-06-15T23:05"),
         slate_game("ATL202606150", "2026-06-15T23:20", away=121, home=144)]
NOW = utc("2026-06-15T07:00")
TODAY = us_day(REPLAY_DAY)  # Mon 15 Jun 2026


def message(the_job) -> str | None:
    with Session(the_job.dbs.live) as session:
        return daily_message(session, the_job.settings, TeamCodes.load(the_job.root), TODAY)


def test_the_message_of_a_saved_run(job):
    the_job = job(FakeSources(GAMES, {"NYA202606150": 0.50, "ATL202606150": 0.62}))
    assert message(the_job) is None  # nothing saved yet
    run_daily(the_job, TODAY, NOW, predict=constant(0.65))
    text = message(the_job)
    assert text.startswith("MLB for Mon 15 Jun (US date): 1 strong pick, 1 price check\n"
                           "Bankroll 10,000 PHP. Paper test not started yet.\n\nSTRONG PICKS\n\n"
                           "1) Yankees to win vs Red Sox (moneyline)\n"
                           "   First pitch 7:05 AM Tue 16 Jun, Manila.\n"
                           "   Reference 2.00 (middle price of 3 books).\n")
    assert "   Why: Home reason." in text
    assert "2) Braves to win vs Mets: " in text and "Reply /odds 2 <your price>" in text


def test_a_paused_run_says_why(job):
    the_job = job(FakeSources(GAMES, {"NYA202606150": 0.50, "ATL202606150": 0.62}))
    with Session(the_job.dbs.live) as session, session.begin():
        add_event(session, "pause", utc("2026-06-15T05:00"), "exams week")
    run_daily(the_job, TODAY, NOW, predict=constant(0.65))
    assert message(the_job) == ("MLB for Mon 15 Jun (US date): no picks today\n"
                                "Why: you paused picks (exams week). Shadow leans are still logged for the go-live "
                                "gate.\nBankroll 10,000 PHP. Paper test not started yet.")


def test_a_blocked_run_and_a_day_without_games(job):
    broken = job(FakeSources(GAMES, {"NYA202606150": 0.50}, fail="odds"))
    run_daily(broken, TODAY, NOW, predict=constant(0.65))
    assert "Why: a data source needs a look (odds: it didn't answer)." in message(broken)
    with Session(broken.dbs.live) as session, session.begin():
        session.delete(session.get(DayRun, TODAY))
    empty = job(FakeSources([], {}))
    run_daily(empty, TODAY, NOW, predict=constant(0.65))
    assert message(empty) is None


# ---------------------------------------------------------------- updates and postponements


AT = utc("2025-07-02T15:02")  # 11:02 PM Wed 2 Jul, Manila


def change(number: int = 2, kind: str = "starter", **values) -> UpdateView:
    """Pick 2 of the mock-up: Nationals game 2 vs Tigers, whose starter changed."""
    base = dict(number=number, kind=kind, strong=True, state="changed", game_id="WAS202507022",
                short="Nationals game 2", away="Tigers", home="Nationals", game_number=2, us_date=DAY,
                starters=[("Tigers", "Jack Flaherty", "Casey Mize")], model_chance=0.45, chance=0.43, edge=-0.007,
                price=2.31, min_odds=2.40, old_min_odds=2.24)
    base.update(values)
    return UpdateView(**base)


def test_a_starter_change_that_ends_a_pick():
    assert update_text(AT, [change()], 0.03) == (
        "Update, 11:02 PM Wed 2 Jul (Manila)\n\n"
        "Pick 2 changed: the Tigers' starter changed (Jack Flaherty out, Casey Mize in).\n"
        "Nationals game 2 now: model 45%, blend 43%.\n"
        "New edge -0.7% at 2.31, so it's no longer a strong pick.\n"
        "If you haven't bet, skip it. If you already bet, nothing to do: it still counts as made.")


def test_a_starter_change_that_leaves_a_pick_strong():
    text = update_text(AT, [change(1, state="still_good", short="Rockies", starters=[("Astros", "Hunter Brown",
                                                                                       "Framber Valdez")],
                                   model_chance=0.34, chance=0.36, edge=0.109, price=3.08, min_odds=2.87)], 0.03)
    assert text.split("\n\n")[1] == ("Pick 1 still good: the Astros' starter changed (Hunter Brown out, Framber "
                                      "Valdez in).\nRockies now: model 34%, blend 36%.\n"
                                      "Edge 10.9% at 3.08: still worth it at 2.87 or better.")


def test_a_price_check_after_a_starter_change_says_its_new_minimum():
    worse = update_text(AT, [change(5, strong=False, edge=0.01, min_odds=2.20, old_min_odds=2.14)], 0.03)
    assert worse.endswith("It now needs 2.20 or better (it was 2.14).")
    better = update_text(AT, [change(5, strong=False, edge=0.04, min_odds=2.05, old_min_odds=2.14)], 0.03)
    assert better.endswith("Worth a bet only at 2.05 or better now (it was 2.14). Reply /odds 5 <your price>")
    assert better.split("\n\n")[1].startswith("Price check 5: the Tigers' starter changed")


def test_a_starter_to_be_decided_a_model_that_cant_run_and_a_new_time():
    tbd = update_text(AT, [change(3, "tbd", game_number=1, starters=[("Tigers", "Tyler Holton", "TBD")])], 0.03)
    assert tbd.split("\n\n")[1] == ("Pick 3 changed: the Tigers' starter for game 1 is now \"to be decided\", and "
                                     "the model can't judge the game without one. If you haven't bet, skip it.")
    failed = update_text(AT, [change(3, "no_model")], 0.03)
    assert failed.split("\n\n")[1].endswith("and the model couldn't judge the game again. If you haven't bet, "
                                             "skip it.")
    moved = update_text(AT, [change(2, "time", first_pitch=utc("2025-07-02T23:45"))], 0.03)
    assert moved.split("\n\n")[1] == "Pick 2: first pitch moved to 7:45 AM Thu 3 Jul, Manila. Nothing else changed."


def test_a_postponement_cancels_every_pick_on_the_game_in_one_block():
    padres = dict(game_id="PHI202507011", away="Padres", home="Phillies", game_number=0, us_date=date(2025, 7, 1),
                  reason="rain", state="cancelled")
    text = update_text(AT, [change(2, "postponed", in_parlay=True, **padres),
                            change(5, "postponed", strong=False, **padres)], 0.03)
    assert text.split("\n\n")[1] == (
        "Game postponed: Padres at Phillies, Tue 1 Jul (rain).\n"
        "Pick 2 and price check 5 are cancelled. If you already bet, check your book's rules; most void the bet.\n"
        "The parlay drops that leg; its other legs still count.")
    one = update_text(AT, [change(4, "cancelled", **{**padres, "reason": None})], 0.03)
    assert one.split("\n\n")[1] == ("Game cancelled: Padres at Phillies, Tue 1 Jul.\nPick 4 is cancelled. If you "
                                     "already bet, check your book's rules; most void the bet.")


def test_a_suspended_game_and_a_replay():
    reds = dict(game_id="BOS202507010", away="Reds", home="Red Sox", game_number=0, us_date=date(2025, 7, 1))
    text = update_text(AT, [change(4, "suspended", state="open", reason="rain", **reds)], 0.03, replay=True)
    assert text == (f"{REPLAY_LINE}\nUpdate, 11:02 PM Wed 2 Jul (Manila)\n\n"
                    "Game suspended: Reds at Red Sox, Tue 1 Jul (rain).\n"
                    "Pick 4 waits for the game to finish and is graded then.")
    assert update_text(AT, [], 0.03) is None


def test_mlbs_reason_for_a_called_off_game():
    assert mlb_reason("Suspended: Rain") == "rain" and mlb_reason("Postponed") is None and mlb_reason(None) is None


# ---------------------------------------------------------------- results


def mock_results(**values) -> ResultsView:
    """The mock-up's results for 2 July."""
    day = ResultsDay(DAY, lines=[
        ResultLine(1, "Rockies to win vs Astros", True, 3.08, "loss", -100.0, -0.085),
        ResultLine(2, "Nationals to win vs Tigers (game 2)", True, 2.31, "win", 131.0, 0.151,
                   mine=[(100, 2.35, 135.0)]),
        ResultLine(3, "Nationals to win vs Tigers (game 1)", True, 2.38, "loss", -100.0, -0.013)],
        parlay=(3, "loss", -100.0), checks_clv=[-0.055, -0.021, -0.014], leans=17, leans_clv=0.0089, played=15,
        closed=15)
    base = dict(days=[day], bankroll=10509.0, start=10000.0, streak=1, paused=None)
    base.update(values)
    return ResultsView(**base)


def test_the_results_read_like_the_approved_mock_up():
    assert results_text(mock_results()) == (
        "Results for Wed 2 Jul (US date)\n\n"
        "1) Rockies to win vs Astros at 3.08: LOST, -100 PHP\n"
        "   CLV -8.5%.\n"
        "2) Nationals to win vs Tigers (game 2) at 2.31: WON, +131 PHP\n"
        "   CLV +15.1%. You placed 100 at 2.35: +135 PHP.\n"
        "3) Nationals to win vs Tigers (game 1) at 2.38: LOST, -100 PHP\n"
        "   CLV -1.3%.\n"
        "Parlay (3 legs): LOST, -100 PHP\n\n"
        "Day: 1 won, 2 lost, -169 PHP with the parlay.\n"
        "Bankroll 10,509 PHP (start 10,000, +5.1%).\n"
        "Losses in a row: 1. Stop rules: none.\n"
        "Price checks not bet: the market moved against all 3 (CLV -5.5%, -2.1%, -1.4%).\n"
        "Shadow leans: 17, average CLV +0.89 points.\n"
        "CLV above 0 means we beat the closing price.\n"
        "Today's picks come at 3:00 PM.")


def test_results_of_a_day_without_strong_picks_are_short():
    day = ResultsDay(DAY, checks_clv=[0.012], leans=13, leans_clv=-0.004, played=15, closed=14)
    assert results_text(mock_results(days=[day], paused="you paused picks (exams week)")) == (
        "Results for Wed 2 Jul (US date): no strong picks.\n"
        "Bankroll 10,509 PHP (start 10,000, +5.1%).\n"
        "Losses in a row: 1. Stop rules: picks are paused (you paused picks (exams week)).\n"
        "Price checks not bet: the market moved our way on it (CLV +1.2%).\n"
        "Shadow leans: 13, average CLV -0.40 points.\n"
        "Closing prices: 14 of 15 games, so some CLV is missing.")
    assert results_text(mock_results(days=[ResultsDay(DAY)])) is None  # no games: nothing to send


def test_a_late_game_a_dropped_pick_a_void_and_a_bet_price_check():
    day = ResultsDay(DAY, lines=[
        ResultLine(1, "Rockies to win vs Astros", True, 3.08, None, None, None),
        ResultLine(2, "Mets to win at Braves", True, 2.10, None, None, None, dropped=True),
        ResultLine(3, "Cubs to win vs Reds", True, 1.95, "void", 0.0, None),
        ResultLine(4, "Blue Jays to win vs Yankees", False, 2.02, "win", None, 0.02, mine=[(100, 2.15, 115.0)])],
        played=2, closed=2)
    text = results_text(mock_results(days=[day]))
    assert "1) Rockies to win vs Astros at 3.08: waiting for the game to finish\n" in text
    assert "2) Mets to win at Braves at 2.10: not bet: your book's price was below the minimum\n" in text
    assert "3) Cubs to win vs Reds at 1.95: VOID, +0 PHP\n" in text
    assert ("4) Blue Jays to win vs Yankees (price check) at 2.02: not a strong pick\n"
            "   CLV +2.0%. You placed 100 at 2.15: +115 PHP.") in text
    assert "Day: 1 void, +0 PHP." in text


def test_an_earlier_days_late_result_gets_its_own_part():
    earlier = ResultsDay(date(2025, 7, 1), lines=[ResultLine(4, "Red Sox to win vs Reds", True, 1.90, "win", 90.0,
                                                             0.01)])
    text = results_text(mock_results(days=[earlier, mock_results().days[0]], replay=True))
    blocks = text.split("\n\n")
    assert blocks[0] == f"{REPLAY_LINE}\nResults for Tue 1 Jul (US date)"
    assert blocks[2] == "Day: 1 won, +90 PHP."
    assert blocks[3] == "Results for Wed 2 Jul (US date)"


# ---------------------------------------------------------------- the weekly summary


def mock_week(**values) -> Week:
    """The mock-up's week of 7 to 13 July 2025."""
    base = dict(first=date(2025, 7, 7), test_week=4, test_weeks=8, games=95, strong=21, won=11, lost=10, staked=2100.0,
                profit=383.0, roi=Range(0.182, -0.28, 0.70, 21), pick_clv=Range(-0.013, -0.036, 0.010, 21),
                leans=Range(0.0102, 0.0045, 0.0157, 76), checks=21, checks_clv=-0.007, parlays=7, parlays_won=1,
                parlay_profit=445.0, baselines={"home": 0.092, "favorite": -0.145},
                best=Extreme("Royals to win vs Mets", date(2025, 7, 13), 0.097, "win"),
                worst=Extreme("Athletics to win vs Braves", date(2025, 7, 10), -0.139, "win"),
                placed=15, skipped=6, skipped_low=4, book_prices=23, bankroll=10828.0, start=10000.0, streak=2)
    base.update(values)
    return Week(**base)


def test_the_weekly_summary_reads_like_the_approved_mock_up():
    assert weekly_text(mock_week()) == (
        "Week 4 of 8: Mon 7 to Sun 13 Jul (US dates)\n\n"
        "Strong picks: 21 (11 won, 10 lost).\n"
        "Profit +383 PHP on 2,100 staked: ROI +18.2%, likely between -28% and +70%. One week proves little.\n"
        "CLV of picks: -1.3% (likely -3.6% to +1.0%).\n"
        "Shadow leans: 76, CLV +1.02 points (likely +0.45 to +1.57). This feeds the go-live gate.\n"
        "Price checks: 21, CLV -0.7%.\n"
        "Parlays: 1 of 7 won, +445 PHP (tracked separately).\n\n"
        "Same 95 games, 100 PHP each at the same prices: every home team +9.2%, every favorite -14.5%.\n\n"
        "Best CLV: Royals to win vs Mets, Sun 13 Jul, +9.7% (won).\n"
        "Worst CLV: Athletics to win vs Braves, Thu 10 Jul, -13.9% (won).\n\n"
        "You placed 15 and skipped 6 (4 because the price was below the minimum). Book prices logged: 23 of the "
        "100 the gate needs.\n"
        "Bankroll 10,828 PHP (start 10,000). Losses in a row: 2.")


def test_a_quiet_week_outside_the_paper_test():
    text = weekly_text(mock_week(first=date(2025, 6, 30), test_week=None, strong=0, won=0, lost=0, staked=0.0,
                                 profit=0.0,
                                 roi=None, pick_clv=None, checks=0, parlays=0, baselines={}, best=None, worst=None,
                                 placed=0, skipped=0, skipped_low=0), replay=True)
    assert text.startswith("REPLAY of a past week, not real picks.\nWeek of Mon 30 Jun to Sun 6 Jul (US dates)\n\n"
                           "No strong picks this week. Skipping is part of the plan.\nShadow leans: 76")
    assert "Price checks" not in text and "Same" not in text and "Best CLV" not in text
    assert "You placed 0 and skipped 0. Book prices logged: 23 of the 100 the gate needs." in text


def test_a_week_whose_last_pick_waits():
    text = weekly_text(mock_week(strong=22))
    assert "Strong picks: 22 (11 won, 10 lost, 1 not graded yet)." in text


# ---------------------------------------------------------------- alerts


def test_the_stop_rule_alerts_match_the_approved_mock_ups():
    assert stop_text("review", 5, 9_500, 10_000) == "\n".join([
        "⛔ PS5: picks are paused after 5 losses in a row.",
        "Shadow leans are still logged. Picks restart when you finish this self-review:",
        "1. Did you bet only the suggested picks, at the suggested stakes?",
        "2. Were your prices at or above the lowest odds shown?",
        "3. Do the 5 losses share a cause: the same team, the same kind of pick, a data problem or a late starter "
        "change?",
        "4. Was their CLV above 0? If yes, the market agreed with us and the losses are likely bad luck. If no, the "
        "model may be off: tell Claude.",
        "When you're done, send /resume reviewed",
    ])
    assert stop_text("drawdown", 2, 7_480, 10_000) == (
        "⛔ PS5: all picks are paused. The bankroll is 7,480 PHP, 25% below its start of 10,000 PHP.\n"
        "This is the stop rule from the Brief: read the checklist in Part C of docs/master-prompt.md before anything "
        "else.\nPicks restart only when you send /resume restart")


def test_a_failed_job_says_what_broke_what_it_means_and_what_to_do():
    text = failed_text("daily", date(2027, 4, 1), "ValueError: no model saved. ")
    assert text.split("\n") == [
        "⚠️ PS5 alert: the daily job failed for US date Thu 1 Apr",
        "What broke: ValueError: no model saved.",
        "What it means: no picks or price checks yet for this US date.",
        "What to do: run python manage.py daily again on the laptop (repeating it is safe). If it fails again, show "
        "Claude the message and today's file in logs/.",
    ]
    assert "What it means: closing prices may be missing" in failed_text("closing", date(2027, 4, 1), "x")
    assert "What broke: an unknown error." in failed_text("weekly", date(2027, 4, 1), " ")
    assert "What it means: its work for the day is not done." in failed_text("weekly", date(2027, 4, 1), "x")
    assert len(failed_text("results", date(2027, 4, 1), "e" * 1_000)) < 700


# ---------------------------------------------------------------- command replies


def test_full_team_names_become_short_ones(project):
    teams = TeamCodes.load(with_static(project))
    text = "Warning: you raised your stake right after a loss (Colorado Rockies to win vs Houston Astros, 100 PHP)."
    assert shorten(text, teams) == "Warning: you raised your stake right after a loss (Rockies to win vs Astros, " \
                                   "100 PHP)."
    assert shorten("New York Yankees to win at New York Mets (game 2)", teams) == "Yankees to win at Mets (game 2)"
    assert shorten(text, None) == text


def test_today_names_what_happened_to_each_number():
    at = datetime(2026, 7, 2, 15, 15, tzinfo=UTC)  # 11:15 PM Manila
    pitch = datetime(2026, 7, 3, 0, 40, tzinfo=UTC)

    def item(number, title, kind="pick", state="open", **more):
        values = {"state_note": None, "stake": 100 if kind == "pick" else 0, "min_odds": 2.98, "book_price": None,
                  "first_pitch": pitch, "started": False, "outcome": None, "profit": None, **more}
        return TodayItem(number, title, kind, state, **values)

    items = [item(1, "Rockies to win vs Astros"),
             item(2, "Nationals to win vs Tigers, game 2", placed=(100, 2.35)),
             item(3, "Nationals to win vs Tigers, game 1", skipped=True),
             item(4, "Blue Jays to win vs Yankees", kind="price_check", min_odds=2.08, book_price=2.01),
             item(5, "Pirates to win vs Cardinals", state="dropped", book_price=2.90),
             item(6, "Padres to win at Phillies", state="cancelled", state_note="postponed (rain)"),
             item(7, "Mets to win vs Braves", state="changed"),
             item(8, "Over 8.5 runs, Cubs at Reds", outcome="win", profit=91.0),
             item(9, "Twins to win vs Royals", kind="price_check", started=True)]
    parlay = Parlay(legs="[1, 2, 3]", price=16.88, stake=100, outcome=None)
    assert today_text(date(2026, 7, 2), at, items, parlay, 100, 640.4).split("\n") == [
        "Thu 2 Jul (US date), as of 11:15 PM Thu 2 Jul Manila",
        "1) Rockies to win vs Astros: strong pick, 100 PHP.",
        "   Bet only at 2.98 or better. First pitch 8:40 AM Fri 3 Jul.",
        "2) Nationals to win vs Tigers, game 2: you placed 100 at 2.35.",
        "3) Nationals to win vs Tigers, game 1: you skipped it.",
        "4) Blue Jays to win vs Yankees: price check, needs 2.08. Your book: 2.01.",
        "5) Pirates to win vs Cardinals: dropped (your book's 2.90 is below 2.98).",
        "6) Padres to win at Phillies: cancelled (postponed (rain)).",
        "7) Mets to win vs Braves: no longer a strong pick (it changed after 3 PM).",
        "8) Over 8.5 runs, Cubs at Reds: WON, +91 PHP.",
        "9) Twins to win vs Royals: price check, game under way.",
        "Parlay: 3 legs at 16.88, 100 PHP.",
        "Your bets so far: 100 PHP. The daily cap is 640 PHP.",
    ]


def test_stats_follow_the_approved_layout(project):
    from src.betting.backtest import Calibration
    from src.betting.gate import GateData
    from src.config import load_config
    from src.pipeline.paper_test import Stats, paper_span

    settings = load_config(project, environ={"PS5_PAPER_TEST_START_DATE": "2026-07-06"}).settings
    gate = GateData("the paper test so far", [0.01] * 76, [], Calibration(95, 0.571, 0.55), 7, 7, 95, 95, 0)
    stats = Stats(paper_span(settings, date(2026, 7, 12)), 10_828, 10_000, 2, None, graded=21, won=11, lost=10,
                  profit=383, roi=Range(0.182, -0.28, 0.70, 21), parlays=7, parlays_won=1, parlay_profit=445,
                  pick_clv=-0.013, gate=gate, leans=Range(0.0102, 0.0045, 0.0157, 76))
    assert stats_text(stats, settings).split("\n") == [
        "Paper test: day 7 of 56 (started Mon 6 Jul).",
        "Bankroll 10,828 PHP (start 10,000, +8.3%).",
        "Strong picks: 21 graded, 11 won, 10 lost, +383 PHP (ROI +18.2%, likely -28% to +70%).",
        "Parlays: 1 of 7 won, +445 PHP.",
        "CLV of picks: -1.3%. Losses in a row: 2.",
        "Stop rules: none.",
        "",
        "Go-live gate so far (all four must pass at week 8):",
        "a) Shadow leans: 76, CLV +1.02 points (likely +0.45 to +1.57). Above 0 so far.",
        "b) Your book's prices: 0 of 100 logged.",
        "c) The model's favored side: predicted 57.1%, won 55.0% of 95 games, 2.1 points apart (it needs 3 or less).",
        "d) On time 7 of 7 days. Closing prices for 95 of 95 games. No data incidents.",
    ]
    stats.paused, stats.gate.incidents = "5 losses in a row; picks are paused until you finish the self-review", 2
    text = stats_text(stats, settings)
    assert "Stop rules: picks are paused (5 losses in a row; picks are paused until you finish" in text
    assert text.endswith("2 data incidents in the last 14 days.")


def test_the_gate_verdict_when_every_bar_passes():
    from src.betting.gate import Bar, GateData, GateResult
    from src.model.metrics import Range
    from src.pipeline.paper_test import Span

    bars = [Bar("a", "shadow leans beat the 3 PM market", "+0.80 points over 412 leans", "+0.20 points to +1.40 points",
                "average above 0", True),
            Bar("b", "my book's prices beat the close", "+1.10% over 130 prices", "+0.30% to +1.90%", "above 0", True),
            Bar("c", "honest chances", "a gap of 1.2 points", "\u2013", "a gap of at most 3 points", True),
            Bar("d", "the system ran reliably", "on time on 98% of 54 game days", "\u2013", "95%", True)]
    data = GateData("the paper test", [], [], None, 54, 53, 700, 690, 0)
    result = GateResult(data, bars, Range(0.031, -0.12, 0.18, 40), -0.15)
    span = Span(date(2027, 3, 24), 8, date(2027, 5, 18), True)
    text = gate_text(result, span, "reports/gate_2027-05-19.md")
    assert text.split("\n")[:3] == [
        "🏁 PS5: the 8-week paper test is over (Wed 24 Mar to Tue 18 May).",
        "Go-live gate: PASS.",
        "a) Shadow leans beat the 3 PM market: PASS. +0.80 points over 412 leans (likely +0.20 points to +1.40 "
        "points)."]
    assert "c) Honest chances: PASS. A gap of 1.2 points." in text
    assert "Profit (never decides): ROI +3.1% over 40 picks, likely -12% to +18%." in text
    assert "Every bar passed. Real money starts only if you agree" in text and "It needs" not in text
    assert text.endswith("The full report: reports/gate_2027-05-19.md")
