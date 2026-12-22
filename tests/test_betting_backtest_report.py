"""Tests for src/betting/backtest_report.py: the backtest report's numbers, chart and bet list.

The whole report is rendered from a real backtest in tests/test_betting_backtest.py; these check the parts.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import date
from types import SimpleNamespace

from src.betting.backtest import Bet, SeasonRun
from src.betting.backtest_report import bankroll_svg, bets_csv, pct, php, points, span
from src.model.metrics import Range

SVG = "{http://www.w3.org/2000/svg}"


def test_numbers_are_written_the_same_way_everywhere():
    assert pct(0.0661) == "+6.6%" and pct(0.0661, 2) == "+6.61%" and pct(0.25, 0, sign=False) == "25%"
    assert pct(None) == "\u2013" and pct(float("inf")) == "\u2013"
    assert points(0.0123) == "+1.23" and points(-0.0073) == "-0.73" and points(None) == "\u2013"
    assert php(1234.4) == "+1,234" and php(-100) == "-100" and php(0) == "0"
    assert span(Range(0.066, -0.103, 0.227, 188)) == "-10.3% to +22.7%"
    assert span(Range(0.0, 0.0, 0.0, 0)) == "\u2013"  # no bets: no range


def test_the_bankroll_chart_is_well_formed_and_shows_the_stop_line():
    run = SeasonRun(2025, 0.03, 10_000.0, days=[date(2025, 7, d) for d in (1, 2, 3)],
                    bankroll=[10_100.0, 9_900.0, 10_300.0])
    svg = bankroll_svg(run)
    root = ET.fromstring(svg)
    assert root.tag == f"{SVG}svg"
    assert root.findall(f".//{SVG}polyline")  # the bankroll's line
    assert "7,500" in svg and "10,000" in svg  # stop 1 (25% down) and the start, as reference lines


def test_every_bet_is_one_csv_row():
    single = Bet(date(2025, 7, 1), "TOR202507010", "single", "home", 0.448, 2.41, 100, True, 0.415)
    parlay = Bet(date(2025, 7, 1), "TOR202507010+MIA202507010", "parlay", "home+home", 0.214, 5.21, 100, True, None)
    run = SeasonRun(2025, 0.03, 10_000.0, singles=[single], parlays=[parlay])
    rows = bets_csv(SimpleNamespace(runs={2025: run})).splitlines()
    assert rows[0] == "season,us_date,kind,game_id,side,chance,price,edge,stake,won,profit,clv"
    assert rows[1] == f"2025,2025-07-01,single,TOR202507010,home,0.4480,2.4100,{0.448 * 2.41 - 1:.4f},100,1,141.00," \
                      f"{2.41 * 0.415 - 1:.4f}"
    assert rows[2].endswith(",100,1,421.00,")  # a parlay without a closing price leaves CLV empty
