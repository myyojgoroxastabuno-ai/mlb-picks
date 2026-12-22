"""Tests for src/model/report.py: the model report's number formats and its reliability chart.

The whole report is rendered from a real walk-forward run in tests/test_model_jobs.py; these check the parts.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

import numpy as np

from src.model.report import ll, pct, reliability_svg, signed, table

SVG = "{http://www.w3.org/2000/svg}"


def test_number_formats():
    assert pct(0.5432) == "54.3%"
    assert ll(0.674812) == "0.6748" and ll(float("nan")) == "\u2013"
    assert signed(0.0007) == "+0.0007" and signed(-0.0011) == "-0.0011"


def test_tables_are_markdown():
    assert table(["Model", "Log loss"], [["Logistic", "0.6748"], ["Elo", "0.6755"]]) == [
        "| Model | Log loss |", "|---|---|", "| Logistic | 0.6748 |", "| Elo | 0.6755 |"]


def test_the_reliability_chart_draws_each_model_and_the_honest_line():
    rng = np.random.default_rng(7)
    chances = rng.uniform(0.3, 0.7, 4000)
    outcomes = (rng.uniform(size=4000) < chances).astype(float)
    elo = np.clip(chances + rng.normal(0, 0.05, 4000), 0.01, 0.99)
    svg = reliability_svg("Home team chances, 2021-2025", [("Model", outcomes, chances), ("Elo", outcomes, elo)])
    root = ET.fromstring(svg)
    assert root.get("aria-label") == "Home team chances, 2021-2025"
    assert len(root.findall(f".//{SVG}polyline")) == 2  # one line per model
    dashed = [line for line in root.iter(f"{SVG}line") if line.get("stroke-dasharray")]
    assert dashed  # the perfectly honest diagonal (and its legend key)
    legend = [t.text for t in root.iter(f"{SVG}text")]
    assert {"Model", "Elo", "Perfectly honest"} <= set(legend)
    # each point says how many games it stands for
    assert all("games: given" in c.findtext(f"{SVG}title") for c in root.iter(f"{SVG}circle")
               if c.find(f"{SVG}title") is not None)


def test_a_model_without_enough_games_is_left_off_the_chart():
    chances = np.full(30, 0.55)
    svg = reliability_svg("Few games", [("Model", np.ones(30), chances)])
    assert ET.fromstring(svg).findall(f".//{SVG}polyline") == []
