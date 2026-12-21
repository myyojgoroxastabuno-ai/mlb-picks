"""The model report: reports/model_report_<version>.md, plus its reliability charts as SVG files.

Every number in it comes from walk-forward predictions: each season predicted by models
that never saw it. It compares the model with every baseline by season, by month and by
team, says plainly whether success criterion 2 is met, and compares with the market
wherever we have odds (2025 until the paid month), however that comes out.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from html import escape

import numpy as np

from src.model.baselines import INPUTS
from src.model.metrics import (
    WORDS,
    brier,
    calibration_error,
    log_loss,
    log_losses,
    paired_bootstrap,
    reliability,
)
from src.model.train import GBM, Candidate, WalkForward, label

BASELINES = ("home", "pythagorean", "elo_sp", "logistic", "lightgbm")
MONTHS = {3: "April", 4: "April", 5: "May", 6: "June", 7: "July", 8: "August", 9: "September", 10: "October",
          11: "October"}  # a few March openers count with April; November's postseason games with October

# The chart's colors: the dataviz skill's validated light palette (slots 1 and 2) and its chrome
SURFACE, INK, INK_2, GRID, AXIS = "#ffffff", "#191919", "#666666", "#e7e7e7", "#c2c2c2"
SERIES = ("#257de0", "#f47230")
DASH = "\u2013"  # an en dash, for empty cells and ranges


def pct(x: float) -> str:
    return f"{x:.1%}"


def ll(x: float) -> str:
    return DASH if not np.isfinite(x) else f"{x:.4f}"


def signed(x: float) -> str:
    return f"{x:+.4f}"


def table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header),
            *["| " + " | ".join(str(c) for c in row) + " |" for row in rows]]


@dataclass(frozen=True)
class Pooled:
    """The counted seasons' games stacked together."""

    y: np.ndarray
    chances: dict[str, np.ndarray]
    seasons: np.ndarray
    months: np.ndarray
    home: np.ndarray
    away: np.ndarray


def pooled(wf: WalkForward, counted_only: bool = True) -> Pooled:
    runs = wf.counted if counted_only else wf.runs
    names = runs[0].chances.keys()
    return Pooled(
        y=np.concatenate([r.test.home_win for r in runs]),
        chances={n: np.concatenate([r.chances[n] for r in runs]) for n in names},
        seasons=np.concatenate([r.test.seasons for r in runs]),
        months=np.concatenate([r.test.months for r in runs]),
        home=np.concatenate([r.test.home_team for r in runs]),
        away=np.concatenate([r.test.away_team for r in runs]),
    )


def _gain_cell(y: np.ndarray, model: np.ndarray, base: np.ndarray, level: float, seed: int) -> list[str]:
    has = ~np.isnan(base)
    if has.sum() < 2:
        return [DASH, DASH, DASH]
    g = paired_bootstrap(log_losses(y[has], model[has]), log_losses(y[has], base[has]), level, seed=seed)
    verdict = "better" if g.low > 0 else ("worse" if g.high < 0 else "can't tell")
    return [f"{int(has.sum()):,}", f"{signed(g.gain)} ({signed(g.low)} to {signed(g.high)})", verdict]


# ---------------------------------------------------------------- the chart


def reliability_svg(title: str, series: Sequence[tuple[str, np.ndarray, np.ndarray]], low: float = 0.2,
                    high: float = 0.8, bins: int = 20, min_games: int = 50) -> str:
    """A static reliability chart: each group of similar chances at (average chance, how often it happened).

    series: (name, outcomes, chances) for up to 2 models. The dashed diagonal is a perfectly honest model.
    """
    width, height = 640, 460
    left, right, top, bottom = 70, 24, 78, 64
    pw, ph = width - left - right, height - top - bottom

    def x(v: float) -> float:
        return left + (v - low) / (high - low) * pw

    def y(v: float) -> float:
        return top + ph - (v - low) / (high - low) * ph

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        f'font-family="-apple-system, Segoe UI, Helvetica, Arial, sans-serif" role="img" '
        f'aria-label="{escape(title)}">',
        f'<rect width="{width}" height="{height}" fill="{SURFACE}"/>',
        f'<text x="{left}" y="26" font-size="15" font-weight="600" fill="{INK}">{escape(title)}</text>',
    ]
    ticks = np.round(np.arange(low, high + 1e-9, 0.05), 2)
    for t in ticks:
        major = abs(t * 10 - round(t * 10)) < 1e-9
        if not major:
            continue
        parts.append(f'<line x1="{left}" x2="{left + pw}" y1="{y(t):.1f}" y2="{y(t):.1f}" stroke="{GRID}" '
                     f'stroke-width="1"/>')
        parts.append(f'<line x1="{x(t):.1f}" x2="{x(t):.1f}" y1="{top}" y2="{top + ph}" stroke="{GRID}" '
                     f'stroke-width="1"/>')
        parts.append(f'<text x="{left - 8}" y="{y(t) + 4:.1f}" font-size="12" fill="{INK_2}" '
                     f'text-anchor="end">{t:.0%}</text>')
        parts.append(f'<text x="{x(t):.1f}" y="{top + ph + 18}" font-size="12" fill="{INK_2}" '
                     f'text-anchor="middle">{t:.0%}</text>')
    parts.append(f'<line x1="{left}" x2="{left + pw}" y1="{top + ph}" y2="{top + ph}" stroke="{AXIS}" '
                 f'stroke-width="1"/>')
    parts.append(f'<line x1="{left}" x2="{left}" y1="{top}" y2="{top + ph}" stroke="{AXIS}" stroke-width="1"/>')
    parts.append(f'<text x="{left + pw / 2}" y="{height - 18}" font-size="12" fill="{INK_2}" '
                 f'text-anchor="middle">Chance given to the home team</text>')
    parts.append(f'<text x="18" y="{top + ph / 2}" font-size="12" fill="{INK_2}" text-anchor="middle" '
                 f'transform="rotate(-90 18 {top + ph / 2})">How often the home team won</text>')
    # the reference line: a perfectly honest model
    parts.append(f'<line x1="{x(low):.1f}" y1="{y(low):.1f}" x2="{x(high):.1f}" y2="{y(high):.1f}" '
                 f'stroke="{INK_2}" stroke-width="1.5" stroke-dasharray="6 4"/>')
    # the legend, one row above the plot
    lx = left
    for (name, _, _), color in zip(series, SERIES, strict=False):
        parts.append(f'<line x1="{lx}" x2="{lx + 22}" y1="50" y2="50" stroke="{color}" stroke-width="2" '
                     f'stroke-linecap="round"/>')
        parts.append(f'<circle cx="{lx + 11}" cy="50" r="4" fill="{color}" stroke="{SURFACE}" stroke-width="2"/>')
        parts.append(f'<text x="{lx + 30}" y="54" font-size="12" fill="{INK}">{escape(name)}</text>')
        lx += 40 + 7 * len(name)
    # the diagonal's name goes in the legend row: on the plot it would sit on top of the points
    parts.append(f'<line x1="{lx}" x2="{lx + 22}" y1="50" y2="50" stroke="{INK_2}" stroke-width="1.5" '
                 f'stroke-dasharray="6 4"/>')
    parts.append(f'<text x="{lx + 30}" y="54" font-size="12" fill="{INK}">Perfectly honest</text>')
    for (_, outcomes, chances), color in zip(series, SERIES, strict=False):
        has = ~np.isnan(chances)
        groups = [g for g in reliability(outcomes[has], chances[has], bins) if g[2] >= min_games
                  and low <= g[3] <= high and low <= g[4] <= high]
        if not groups:
            continue
        points = " ".join(f"{x(mean_p):.1f},{y(actual):.1f}" for _, _, _, mean_p, actual in groups)
        parts.append(f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="2" '
                     f'stroke-linejoin="round" stroke-linecap="round"/>')
        for _, _, n, mean_p, actual in groups:
            parts.append(f'<circle cx="{x(mean_p):.1f}" cy="{y(actual):.1f}" r="4" fill="{color}" stroke="{SURFACE}" '
                         f'stroke-width="2"><title>{n:,} games: given {mean_p:.1%}, won {actual:.1%}</title></circle>')
    parts.append(f'<text x="{left}" y="{height - 2}" font-size="11" fill="{INK_2}">Groups of similar chances, '
                 f'{min_games} games or more each. Points on the dashed line mean the chances were honest.</text>')
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


# ---------------------------------------------------------------- the report


def render(version: str, wf: WalkForward, candidate: Candidate, settings: object, team_name: Callable[[int], str],
           charts: dict[str, str], when: str) -> str:
    """The whole report, in Markdown. charts maps a chart's purpose to its SVG file name."""
    s = settings
    level = s.success.confidence_level
    seed = s.model.seed
    winner = wf.winner
    p = pooled(wf)
    counted = ", ".join(str(r.season) for r in wf.counted)
    c2 = wf.criterion2
    other = "logistic" if winner == "lightgbm" else "lightgbm"
    lines = [
        f"# Model report: {version} (moneyline)",
        "",
        f"Made {when}. Every number below comes from walk-forward testing: each season was predicted by models "
        f"trained only on earlier seasons (from {s.model.first_train_season}), tuned and calibrated on the season "
        "just before it. 2020 is shown but not counted. "
        f"2026, the final exam, was not read: it runs once with `python manage.py train --final` (Phase 5).",
        "",
        "## In plain words",
        "",
    ]
    keep = (f"**{label(winner)} is the model.** Over the counted seasons ({counted}) its log loss is "
            f"{ll(wf.pooled[winner])}, against {ll(wf.pooled[other])} for {label(other)}. ")
    keep += ("LightGBM is kept because it beat the logistic regression, as the Brief requires."
             if winner == "lightgbm" else
             "LightGBM didn't beat the logistic regression, so the logistic regression is the model (the Brief).")
    lines += [keep, ""]
    verdict = "met" if c2.passed else "not met"
    lines += [
        f"**Success criterion 2 (moneyline) is {verdict} on the development seasons.** It needs a lower log loss "
        f"than Elo with a starting-pitcher adjustment over all counted games, with the 95% range above zero, and in "
        f"at least {c2.needed} of {c2.seasons} seasons. The gain is {signed(c2.gain.gain)} a game "
        f"(95% range {signed(c2.gain.low)} to {signed(c2.gain.high)}, {c2.gain.games:,} games), and the model "
        f"was better in {c2.seasons_won} of {c2.seasons} seasons. The criterion's last part, not being worse on "
        "2026, waits for the final exam.",
        "",
    ]
    if "market" in p.chances and (~np.isnan(p.chances["market"])).any():
        has = ~np.isnan(p.chances["market"])
        m_ll, ours = log_loss(p.y[has], p.chances["market"][has]), log_loss(p.y[has], p.chances[winner][has])
        seasons_with = sorted(set(p.seasons[has].tolist()))
        lines += [
            f"**Against the market** ({', '.join(map(str, seasons_with))}, {int(has.sum()):,} games with odds): "
            f"the model's log loss is {ll(ours)} and the market's at 3 PM is {ll(m_ll)}. "
            + ("The model alone was sharper than the market." if ours < m_ll else
               "The market alone was sharper than the model, as expected: the market is the toughest test. "
               "What matters next is whether the model adds anything to the market (success criterion 3, "
               "Phase 5's blend).")
            + " 2025's 3 PM price is the free set's opening price; other seasons wait for the paid month.",
            "",
        ]
    lines += ["## What the measures mean", "", *[f"- {text}" for key, text in WORDS.items() if key != "mae_runs"], ""]

    # by season
    names = [n for n in ("lightgbm", "logistic", "elo_sp", "pythagorean", "home", "market", "market_close")
             if n in wf.runs[0].chances]
    lines += ["## Log loss by season", "", f"Lower is better. The model's column is in bold; {DASH} means no odds that "
              "season.",
              ""]
    rows = []
    for r in wf.runs:
        cells = [f"{r.season}{'' if r.counted else ' (not counted)'}", f"{len(r.test):,}"]
        for n in names:
            c = r.chances[n]
            has = ~np.isnan(c)
            value = ll(log_loss(r.test.home_win[has], c[has])) if has.any() else DASH
            cells.append(f"**{value}**" if n == winner else value)
        mine = log_loss(r.test.home_win, r.chances[winner])
        elo = log_loss(r.test.home_win, r.chances["elo_sp"])
        cells.append("yes" if mine < elo else "no")
        rows.append(cells)
    total = ["**Counted seasons**", f"{len(p.y):,}"]
    for n in names:
        total.append(f"**{ll(wf.pooled[n])}**" if n == winner else ll(wf.pooled[n]))
    total.append(f"{c2.seasons_won} of {c2.seasons}")
    lines += table(["Season", "Games", *[label(n) for n in names], "Model beats Elo + starters"], [*rows, total])
    lines.append("")

    # gains with ranges
    lines += [f"## {label(winner)} against each baseline", "",
              "The gain is the baseline's log loss minus the model's, per game, over the counted seasons "
              f"(above zero: the model is better), with its {level:.0%} range from {2000:,} paired resamples. "
              "Against the market, only games with odds count.", ""]
    rows = []
    for n in names:
        if n == winner:
            continue
        rows.append([label(n), *_gain_cell(p.y, p.chances[winner], p.chances[n], level, seed)])
    lines += table(["Baseline", "Games", "Gain (95% range)", "Verdict"], rows)
    lines.append("")

    # other measures
    lines += ["## Other measures (counted seasons)", ""]
    rows = []
    for n in names:
        c = p.chances[n]
        has = ~np.isnan(c)
        if not has.any():
            continue
        y = p.y[has]
        rows.append([label(n), f"{int(has.sum()):,}", ll(log_loss(y, c[has])), f"{brier(y, c[has]):.4f}",
                     pct(float(np.mean((c[has] >= 0.5) == (y == 1)))), f"{100 * calibration_error(y, c[has]):.1f}"])
    lines += table(["Model", "Games", "Log loss", "Brier", "Accuracy", "Calibration error (points)"], rows)
    lines.append("")

    # by month
    lines += ["## By month (counted seasons)", "",
              "April includes the few March openers, and October the postseason's November games. Early-season "
              "numbers lean most on last season, so April is the month to watch.", ""]
    rows = []
    month_names = np.array([MONTHS.get(int(m), "Other") for m in p.months])
    for month in ("April", "May", "June", "July", "August", "September", "October"):
        inside = month_names == month
        if not inside.any():
            continue
        y = p.y[inside]
        mine = p.chances[winner][inside]
        cells = [month, f"{int(inside.sum()):,}", ll(log_loss(y, mine)), ll(log_loss(y, p.chances["elo_sp"][inside])),
                 signed(log_loss(y, p.chances["elo_sp"][inside]) - log_loss(y, mine))]
        if "market" in p.chances:
            m = p.chances["market"][inside]
            has = ~np.isnan(m)
            cells += ([f"{int(has.sum()):,}", ll(log_loss(y[has], mine[has])), ll(log_loss(y[has], m[has]))]
                      if has.any() else ["0", DASH, DASH])
        rows.append(cells)
    header = ["Month", "Games", label(winner), "Elo + starters", "Gain over Elo + starters"]
    if "market" in p.chances:
        header += ["Games with odds", f"{label(winner)} on those", "Market at 3 PM"]
    lines += table(header, rows)
    lines.append("")

    # by team
    lines += ["## By team (counted seasons)", "",
              "Each game counts for both of its teams. A team where the model does worse than Elo is worth a look, "
              "but with about 900 games a team, gaps under 0.01 are mostly luck.", ""]
    rows = []
    for team in sorted(set(p.home.tolist()) | set(p.away.tolist()), key=team_name):
        inside = (p.home == team) | (p.away == team)
        y = p.y[inside]
        mine, elo = p.chances[winner][inside], p.chances["elo_sp"][inside]
        cells = [team_name(team), f"{int(inside.sum()):,}", ll(log_loss(y, mine)), ll(log_loss(y, elo)),
                 signed(log_loss(y, elo) - log_loss(y, mine))]
        if "market" in p.chances:
            m = p.chances["market"][inside]
            has = ~np.isnan(m)
            cells += [ll(log_loss(y[has], mine[has])) if has.any() else DASH,
                      ll(log_loss(y[has], m[has])) if has.any() else DASH]
        rows.append(cells)
    header = ["Team", "Games", label(winner), "Elo + starters", "Gain over Elo + starters"]
    if "market" in p.chances:
        header += [f"{label(winner)}, games with odds", "Market at 3 PM"]
    lines += table(header, rows)
    lines.append("")

    # calibration
    lines += ["## Calibration: are the chances honest?", "",
              f"Calibration method: {s.model.calibration}. Each test season's correction was fitted on the season "
              "before it, from a model that hadn't seen that season either. Below, the same predictions before and "
              "after the correction.", ""]
    for purpose, file in charts.items():
        lines += [f"![{purpose}]({file})", ""]
    rows = []
    for r in wf.runs:
        y = r.test.home_win
        raw, cal = r.raw[winner], r.chances[winner]
        rows.append([str(r.season), ll(log_loss(y, raw)), ll(log_loss(y, cal)), f"{brier(y, raw):.4f}",
                     f"{brier(y, cal):.4f}", r.tuned[winner].calibrator.describe()])
    lines += table(["Season", "Log loss before", "Log loss after", "Brier before", "Brier after", "The correction"],
                   rows)
    worse = sum(log_loss(r.test.home_win, r.chances[winner]) > log_loss(r.test.home_win, r.raw[winner])
                for r in wf.runs)
    before = log_loss(p.y, np.concatenate([r.raw[winner] for r in wf.counted]))
    lines += ["", f"Over the counted seasons the log loss is {ll(before)} before the correction and "
              f"{ll(wf.pooled[winner])} after. The correction made it worse in {worse} of {len(wf.runs)} seasons."
              + (" The model was already close to honest, so the correction, fitted on one season, mostly carried "
                 "that season's noise (like its home-field level) into the next. It stays as designed: changing it "
                 "now would mean choosing on these test results." if worse > len(wf.runs) / 2 else "")]
    lines += ["", "Reliability numbers behind the chart (counted seasons, groups of 5 points):", ""]
    rows = []
    for low, high, n, mean_p, actual in reliability(p.y, p.chances[winner], 20):
        if n >= 50:
            elo = p.chances["elo_sp"]
            inside = (elo >= low) & (elo < high)
            rows.append([f"{low:.0%}{DASH}{high:.0%}", f"{n:,}", pct(mean_p), pct(actual),
                         f"{int(inside.sum()):,}", pct(float(p.y[inside].mean())) if inside.any() else DASH])
    lines += table(["Chance given", f"{label(winner)} games", "Average chance", "Home team won",
                    "Elo + starters games", "Home team won"], rows)
    lines.append("")

    # tuning
    lines += ["## Tuning: the setting chosen for each season", "",
              "Chosen on the season before the test season (the last season of each training window), never on the "
              f"test season. LightGBM's grid has {len(wf.runs[0].tuned['lightgbm'].losses)} settings; the logistic "
              f"regression's has {len(wf.runs[0].tuned['logistic'].losses)}.", ""]
    rows = []
    for r in wf.runs:
        g, lr = r.tuned["lightgbm"], r.tuned["logistic"]
        rows.append([str(r.season), str(r.season - 1),
                     f"{g.setting['num_leaves']} leaves, {g.setting['rounds']} trees, {g.setting['min_data_in_leaf']} "
                     f"games a leaf, L2 {g.setting['lambda_l2']:g}", f"penalty {lr.setting['penalty']:g}"])
    lines += table(["Test season", "Tuned on", "LightGBM", "Logistic regression"], rows)
    lines.append("")

    # the candidate
    w = candidate.windows
    lines += ["## The candidate model for live picks", "",
              f"- {label(candidate.learner)}, trained on {min(w.train)} to {max(w.train)}, tuned and calibrated on "
              f"{w.tune}, older seasons weighted {s.model.season_decay} per season back.",
              f"- {candidate.model.describe() if isinstance(candidate.model, GBM) else 'Weights below.'}",
              f"- {candidate.calibrator.describe()}",
              "- Status: candidate. It becomes live with `python manage.py promote <version>` before the paper test, "
              "and stays frozen for the whole paper test.", ""]
    model = candidate.model
    if isinstance(model, GBM):
        lines += ["What it leans on most (share of the total improvement its trees made):", ""]
        lines += table(["Input", "Share"], [[name, pct(share)] for name, share in model.importance(15)])
    else:
        lines += ["Its weights, on inputs scaled to the same spread (so they compare): a positive weight means a "
                  "bigger home-minus-away number raises the home team's chance.", ""]
        order = np.argsort(-np.abs(model.coef))
        lines += table(["Input", "Weight"], [[INPUTS[model.inputs[i]].words, f"{model.coef[i]:+.3f}"]
                                             for i in order])
    lines.append("")
    lines += ["## Honest notes", "",
              "- Criterion 2's last part (not worse than Elo + starters on 2026) waits for the final exam, which runs "
              "once and is reported as it is.",
              "- The market comparison covers only seasons with odds. 2025's 3 PM price is the free set's opening "
              "price, which knows a little less than a 3 PM price would.",
              "- 2020 (60 games, no fans) is shown but not counted, as the Brief says; it is still used for training "
              "and, for 2021, as the tuning season (the last season of that training window).",
              "- Every chance in this report was made without seeing its own season's results. The partner check "
              "reads `windows()` in `src/model/train.py`, where every range is checked again in code.", ""]
    return "\n".join(lines)
