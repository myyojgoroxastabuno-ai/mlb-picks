"""The backtest report in plain words, with a bankroll chart for each season."""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date
from html import escape

import numpy as np

from src.betting.backtest import DASH, EDGE_BUCKETS, Backtest, Bet, SeasonRun, Summary, bucket, summarize
from src.model.metrics import Range, bootstrap_mean
from src.model.report import AXIS, GRID, INK, INK_2, SERIES, SURFACE

LUCK_BETS = 150  # the phase's example: what 150 bets can and can't show


BASELINE_NAMES = {"model": "The model", "elo_sp": "Elo with starters", "pythagorean": "Pythagorean",
                  "home": "Always the home team (its training home rate)"}
IN_A_SENTENCE = {"elo_sp": "Elo with starters", "pythagorean": "the Pythagorean baseline",
                 "home": "the always-home baseline"}


def pct(value: float, digits: int = 1, sign: bool = True) -> str:
    if value is None or not math.isfinite(value):
        return DASH
    if round(value, digits + 2) == 0:
        value = 0.0  # never show -0.00%
    return f"{value:+.{digits}%}" if sign else f"{value:.{digits}%}"


def span(r: Range, digits: int = 1) -> str:
    if r.count == 0 or not math.isfinite(r.low):
        return DASH
    return f"{r.low:+.{digits}%} to {r.high:+.{digits}%}"


def points(value: float) -> str:
    """A chance difference in percentage points: 0.0123 -> +1.23."""
    if value is None or not math.isfinite(value):
        return DASH
    return f"{0.0 if round(value * 100, 2) == 0 else value * 100:+.2f}"


def php(value: float) -> str:
    return f"{value:+,.0f}" if value else "0"


# ---------------------------------------------------------------- the bankroll chart


def bankroll_svg(run: SeasonRun) -> str:
    """The bankroll at the end of each game day, with the start and stop 1 as dashed reference lines."""
    width, height = 640, 330
    left, right, top, bottom = 78, 150, 52, 44
    pw, ph = width - left - right, height - top - bottom
    values = run.bankroll or [run.start]
    stop = run.start * 0.75
    low = min(min(values), stop) - run.start * 0.03
    high = max(max(values), run.start) + run.start * 0.03
    step = 500 if high - low <= 6000 else 1000
    n = max(len(values) - 1, 1)

    def x(i: float) -> float:
        return left + i / n * pw

    def y(v: float) -> float:
        return top + ph - (v - low) / (high - low) * ph

    title = f"Bankroll through {run.season}, PHP"
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        f'font-family="-apple-system, Segoe UI, Helvetica, Arial, sans-serif" role="img" aria-label="{escape(title)}">',
        f'<rect width="{width}" height="{height}" fill="{SURFACE}"/>',
        f'<text x="{left}" y="26" font-size="15" font-weight="600" fill="{INK}">{escape(title)}</text>',
    ]
    tick = math.ceil(low / step) * step
    while tick <= high:
        parts.append(f'<line x1="{left}" x2="{left + pw}" y1="{y(tick):.1f}" y2="{y(tick):.1f}" stroke="{GRID}" '
                     'stroke-width="1"/>')
        parts.append(f'<text x="{left - 8}" y="{y(tick) + 4:.1f}" font-size="12" fill="{INK_2}" '
                     f'text-anchor="end">{tick:,.0f}</text>')
        tick += step
    parts.append(f'<line x1="{left}" x2="{left + pw}" y1="{top + ph}" y2="{top + ph}" stroke="{AXIS}" '
                 'stroke-width="1"/>')
    starts: list[tuple[int, date]] = []
    for i, day in enumerate(run.days):
        if not starts or (day.year, day.month) != (starts[-1][1].year, starts[-1][1].month):
            starts.append((i, day))
    for k, (i, day) in enumerate(starts):
        if k + 1 < len(starts) and x(starts[k + 1][0]) - x(i) < 30:
            continue  # a month with only a few game days (like March) would overlap the next month's name
        parts.append(f'<text x="{x(i):.1f}" y="{top + ph + 18}" font-size="12" fill="{INK_2}" '
                     f'text-anchor="middle">{day:%b}</text>')
    for level, name in ((run.start, f"Start: {run.start:,.0f}"), (stop, f"Stop 1: {stop:,.0f}")):
        parts.append(f'<line x1="{left}" x2="{left + pw}" y1="{y(level):.1f}" y2="{y(level):.1f}" stroke="{INK_2}" '
                     'stroke-width="1.5" stroke-dasharray="6 4"/>')
        parts.append(f'<text x="{left + pw + 8}" y="{y(level) + 4:.1f}" font-size="12" fill="{INK_2}">{name}</text>')
    if len(values) > 1:
        line = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(values))
        parts.append(f'<polyline points="{line}" fill="none" stroke="{SERIES[0]}" stroke-width="2" '
                     'stroke-linejoin="round" stroke-linecap="round"/>')
    end_y = y(values[-1])
    if abs(end_y - y(run.start)) < 14 or abs(end_y - y(stop)) < 14:  # keep the label clear of the reference names
        end_y -= 16
    parts.append(f'<circle cx="{x(len(values) - 1):.1f}" cy="{y(values[-1]):.1f}" r="4" fill="{SERIES[0]}" '
                 f'stroke="{SURFACE}" stroke-width="2"/>')
    parts.append(f'<text x="{left + pw + 8}" y="{end_y + 4:.1f}" font-size="12" font-weight="600" fill="{INK}">'
                 f'End: {values[-1]:,.0f}</text>')
    parts.append(f'<text x="{left}" y="{height - 4}" font-size="11" fill="{INK_2}">One point per game day: the '
                 'bankroll after that day\'s results. Dashed: the start and the stop-1 level.</text>')
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


# ---------------------------------------------------------------- the report


def _summary_row(name: str, s: Summary) -> str:
    return (f"| {name} | {s.bets:,} | {pct(s.win_rate, 1, False) if s.bets else DASH} | {s.units:+.1f} | "
            f"{pct(s.roi.mean) if s.bets else DASH} | {span(s.roi) if s.bets else DASH} | "
            f"{pct(s.clv.mean, 2) if s.clv.count else DASH} |")


def _luck(bt: Backtest) -> list[str]:
    singles = bt.singles
    units = np.array([b.units for b in singles])
    sd_units = float(units.std(ddof=1)) if len(units) >= 30 else 1.0
    home = [b for r in bt.runs.values() for b in r.baselines.get("home", [])]
    clvs = np.array([b.clv for b in home if b.clv is not None])
    sd_clv = float(clvs.std(ddof=1)) if len(clvs) >= 30 else 0.04
    roi_half = 1.96 * sd_units / math.sqrt(LUCK_BETS)
    clv_half = 1.96 * sd_clv / math.sqrt(LUCK_BETS)
    roi_bets = (1.96 * sd_units / 0.03) ** 2
    clv_bets = (1.96 * sd_clv / 0.01) ** 2
    basis = "these picks" if len(units) >= 30 else "a bet near even odds (too few picks here to measure)"
    return [
        "## The luck check", "",
        f"A single bet's result swings a lot: it wins about {sd_units:.2f} units more or less than average ({basis}). "
        f"Over {LUCK_BETS} bets those swings still leave ROI's likely range about {roi_half * 100:.0f} points either "
        "side, "
        f"so \"ROI +4%\" from {LUCK_BETS} bets really means \"somewhere between {0.04 - roi_half:+.0%} and "
        f"{0.04 + roi_half:+.0%}\". A real 3% edge and no edge at all look the same. To tell a 3% edge from zero by "
        f"profit alone takes about {roi_bets:,.0f} bets, years of our pick rate.", "",
        f"CLV moves far less from bet to bet: about {sd_clv:.1%} (measured on every game's closing price this "
        f"backtest). Over {LUCK_BETS} bets its likely range is about {clv_half * 100:.2f} points either side, and "
        "about "
        f"{clv_bets:,.0f} bets tell an average CLV of +1% from zero. That's why the go-live gate judges CLV, not "
        "profit: beating the closing price is what a real edge looks like, and it shows long before profit can.", "",
    ]


def _season_rows(bt: Backtest) -> list[str]:
    rows = ["| Season | Game days | Strong picks | Won | Win rate | Profit (PHP) | Units | ROI | ROI likely range | "
            "Biggest drop (PHP) | Longest losing streak | Picks' CLV |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for season, run in bt.runs.items():
        s = summarize(run.singles, bt.level)
        rows.append(f"| {season} | {len(run.days)} | {s.bets} | {s.won} | "
                    f"{pct(s.win_rate, 1, False) if s.bets else DASH} | {php(s.profit)} | {s.units:+.1f} | "
                    f"{pct(s.roi.mean) if s.bets else DASH} | {span(s.roi) if s.bets else DASH} | "
                    f"{run.biggest_drop:,.0f} | {run.longest_streak} | {pct(s.clv.mean, 2) if s.clv.count else DASH} |")
    return rows


def _lean_rows(bt: Backtest) -> list[str]:
    rows = ["| Season | Leans | Average CLV (points) | 95% range | Share that gained |", "|---|---|---|---|---|"]
    for season, run in bt.runs.items():
        clvs = np.array([x.clv for x in run.leans if x.clv is not None])
        if not len(clvs):
            rows.append(f"| {season} | {len(run.leans):,} | {DASH} | {DASH} | {DASH} |")
            continue
        r = bootstrap_mean(clvs, bt.level)
        rows.append(f"| {season} | {len(run.leans):,} | {points(r.mean)} | {points(r.low)} to {points(r.high)} | "
                    f"{(clvs > 0).mean():.0%} |")
    return rows


def _lean_comparison(bt: Backtest) -> list[str]:
    """The same lean rule on the simpler baselines' walk-forward chances: an early price can be easy to beat."""
    others = {k: v for k, v in bt.lean_comparison.items() if k != "model"}
    if not others:
        return []
    rows = ["For comparison, the same rule on the simpler baselines' walk-forward chances, over the same games:", "",
            "| Whose leans | Leans | Average CLV (points) | 95% range |", "|---|---|---|---|"]
    for name, r in bt.lean_comparison.items():
        cells = f"{points(r.mean)} | {points(r.low)} to {points(r.high)}" if r.count else f"{DASH} | {DASH}"
        rows.append(f"| {BASELINE_NAMES.get(name, name)} | {r.count:,} | {cells} |")
    model = bt.lean_comparison.get("model")
    best = max(others.items(), key=lambda kv: kv[1].mean if kv[1].count else -math.inf)
    if model is not None and model.count and best[1].count and best[1].mean > 0:
        rows += ["", f"Even the leans of {IN_A_SENTENCE.get(best[0], best[0])} gained {points(best[1].mean)} points: "
                 "an early price (here the opening line) is easier to beat than a later one, so the model's own "
                 f"{points(model.mean)} counts only as far as it beats the baselines. The paper test's 3 PM prices "
                 "are the real test."]
    return [*rows, ""]


def _edge_rows(singles: Sequence[Bet], level: float) -> list[str]:
    rows = ["| Edge at the price we could get | Bets | Won | Win rate | Profit (PHP) | ROI | Picks' CLV |",
            "|---|---|---|---|---|---|---|"]
    for _, _, name in EDGE_BUCKETS:
        group = [b for b in singles if bucket(b.edge) == name]
        s = summarize(group, level)
        rows.append(f"| {name} | {s.bets} | {s.won} | {pct(s.win_rate, 1, False) if s.bets else DASH} | "
                    f"{php(s.profit)} | {pct(s.roi.mean) if s.bets else DASH} | "
                    f"{pct(s.clv.mean, 2) if s.clv.count else DASH} |")
    return rows


def _side_rows(singles: Sequence[Bet], level: float) -> list[str]:
    rows = ["| Side | Bets | Won | Win rate | Profit (PHP) | ROI | Picks' CLV |", "|---|---|---|---|---|---|---|"]
    for side, name in (("home", "The home team"), ("away", "The away team")):
        s = summarize([b for b in singles if b.side == side], level)
        rows.append(f"| {name} | {s.bets} | {s.won} | {pct(s.win_rate, 1, False) if s.bets else DASH} | "
                    f"{php(s.profit)} | {pct(s.roi.mean) if s.bets else DASH} | "
                    f"{pct(s.clv.mean, 2) if s.clv.count else DASH} |")
    return rows


def _worse_rows(bt: Backtest, setting: float) -> list[str]:
    rows = ["| Prices made worse by | Strong picks | Won | Profit (PHP) | ROI | Picks' CLV |",
            "|---|---|---|---|---|---|"]
    runs = {setting: bt.runs, **bt.worse}
    for worse_by in sorted(runs):
        bets = [b for r in runs[worse_by].values() for b in r.singles]
        s = summarize(bets, bt.level)
        name = f"{worse_by:.0%}" + (" (the setting)" if worse_by == setting else "")
        if abs(worse_by - 0.05) < 1e-9:
            name += ": about a real book's 3 PM price made 3% worse"
        rows.append(f"| {name} | {s.bets} | {s.won} | {php(s.profit)} | {pct(s.roi.mean) if s.bets else DASH} | "
                    f"{pct(s.clv.mean, 2) if s.clv.count else DASH} |")
    return rows


def _plain_words(bt: Backtest) -> list[str]:
    lines = []
    for season, run in bt.runs.items():
        s = summarize(run.singles, bt.level)
        pick_days = len({b.us_date for b in run.singles})
        if s.bets:
            text = (f"In {season} the system would have made **{s.bets} strong picks** on {pick_days} of "
                    f"{len(run.days)} game days and won {s.won} ({pct(s.win_rate, 0, False)}): a profit of "
                    f"{php(s.profit)} PHP ({s.units:+.1f} units of {run.singles[0].stake} PHP), an ROI of "
                    f"{pct(s.roi.mean)}, likely between {pct(s.roi.low)} and {pct(s.roi.high)}.")
            if s.clv.count:
                beat = ("beat the closing price on average" if s.clv.mean > 0 else
                        "didn't beat the closing price on average")
                text += (f" Its picks {beat}: their CLV was {pct(s.clv.mean, 2)}, likely between "
                         f"{pct(s.clv.low, 2)} and {pct(s.clv.high, 2)}.")
        else:
            text = (f"In {season} the system would have made **no strong picks**: no side reached a 3% edge at the "
                    "price we could get. \"No picks today\" is a good result, and a season of them means the blend "
                    "never trusted the model enough to beat the margin.")
        lines += [text, ""]
        clvs = np.array([x.clv for x in run.leans if x.clv is not None])
        if len(clvs):
            r = bootstrap_mean(clvs, bt.level)
            verdict = ("so the market moved toward the model more often than away from it" if r.low > 0 else
                       "so the market moved away from the model" if r.high < 0 else
                       "too close to call: the range includes zero")
            lines += [f"Its {len(run.leans):,} shadow leans had an average CLV of {points(r.mean)} points (likely "
                      f"between {points(r.low)} and {points(r.high)}), {verdict}.", ""]
        home = summarize(run.baselines.get("home", []), bt.level)
        fav = summarize(run.baselines.get("favorite", []), bt.level)
        if home.bets:
            lines += [f"Betting every game's home team at the same prices would have returned {pct(home.roi.mean)}, "
                      f"and every favorite {pct(fav.roi.mean)}: that's the bookmaker's margin at work.", ""]
    return lines


def render(bt: Backtest, settings: object, when: str, charts: dict[int, str]) -> str:
    money = settings.money  # type: ignore[attr-defined]
    starting = settings.bankroll.starting_php  # type: ignore[attr-defined]
    seasons = ", ".join(map(str, bt.runs)) or "none"
    lines = [
        f"# Backtest: model {bt.version}", "",
        f"Made {when}. Seasons replayed: {seasons}."
        + (f" Waiting for odds (the paid month): {', '.join(map(str, bt.waiting))}." if bt.waiting else ""), "",
        f"Each season is replayed day by day from a starting bankroll of {starting:,} PHP, using only what was "
        "known at 3 PM Manila each day: the model's "
        "walk-forward chances (made without seeing their season), the market's 3 PM prices and the money rules. "
        f"Every pick is priced at the reference price made {money.reference_odds_worse_by:.0%} worse and settled "
        "with the real result. Nothing here was bet, and nothing here goes into the paper test's records.", "",
    ]
    if not bt.runs:
        lines += ["No development season has odds yet, so there is nothing to replay. The free 2025 set comes with "
                  "`python manage.py backfill-extra`.", ""]
        return "\n".join(lines)
    lines += ["## In plain words", "", *_plain_words(bt)]
    lines += ["## Season by season", "", *_season_rows(bt), "",
              "Units: profit divided by the fixed stake (1% of the starting bankroll). ROI: profit for each peso "
              "staked. CLV at the bet's price: price x the closing no-vig chance - 1, above 0 when we beat the close.",
              ""]
    lines += ["## Parlays (tracked separately)", "",
              "| Season | Parlays | Won | Profit (PHP) | ROI |", "|---|---|---|---|---|"]
    for season, run in bt.runs.items():
        s = summarize(run.parlays, bt.level)
        lines.append(f"| {season} | {s.bets} | {s.won} | {php(s.profit)} | {pct(s.roi.mean) if s.bets else DASH} |")
    lines += ["", "## Shadow leans", "",
              f"Every game where the model's own chance beat the market's 3 PM no-vig chance by "
              f"{money.lean_min_gap * 100:.0f} point or more. CLV: the side's closing no-vig chance minus its 3 PM "
              "one, in percentage points. Go-live bar (a) needs the average above zero with its whole 95% range above "
              "zero.", "", *_lean_rows(bt), "", *_lean_comparison(bt)]
    every = summarize(bt.singles, bt.level)
    homes = [b for r in bt.runs.values() for b in r.baselines.get("home", [])]
    favorites = [b for r in bt.runs.values() for b in r.baselines.get("favorite", [])]
    lines += ["## Against flat betting", "",
              "The same prices, the fixed stake on every game, no stop rules.", "",
              "| Strategy | Bets | Win rate | Profit (units) | ROI | ROI likely range | CLV |",
              "|---|---|---|---|---|---|---|",
              _summary_row("The strong picks", every), _summary_row("Always the home team", summarize(homes, bt.level)),
              _summary_row("Always the favorite", summarize(favorites, bt.level)), ""]
    parlays = summarize(bt.parlays, bt.level)
    lines += ["## By bet type", "", "| Bet type | Bets | Won | Profit (PHP) | ROI | CLV |", "|---|---|---|---|---|---|",
              f"| Moneyline singles | {every.bets} | {every.won} | {php(every.profit)} | "
              f"{pct(every.roi.mean) if every.bets else DASH} | "
              f"{pct(every.clv.mean, 2) if every.clv.count else DASH} |",
              f"| Parlays | {parlays.bets} | {parlays.won} | {php(parlays.profit)} | "
              f"{pct(parlays.roi.mean) if parlays.bets else DASH} | "
              f"{pct(parlays.clv.mean, 2) if parlays.clv.count else DASH} |", "",
              "Totals join in week 10, with their own model.", ""]
    lines += ["## By edge size", "", *_edge_rows(bt.singles, bt.level), ""]
    lines += ["## By side", "", *_side_rows(bt.singles, bt.level), "",
              "Picks that lean heavily to one side can come from one season's home record (the blend's intercept) "
              "rather than from the model; compare with always betting the home team above.", ""]
    lines += ["## If my book's prices were worse", "",
              "2025's 3 PM prices are the free set's fair opening prices, with no bookmaker margin, so they're kinder "
              "than a real book's. The same seasons at worse prices:", "",
              *_worse_rows(bt, money.reference_odds_worse_by), ""]
    lines += ["## The blend in the backtest", "",
              "Refitted at the start of each month on every earlier game with odds, never a later one. Live picks "
              "use the weights in `config/settings.toml`, refitted only between seasons.", "",
              "| Season | From | Blend used |", "|---|---|---|"]
    for season, run in bt.runs.items():
        lines += [f"| {season} | {r.from_day:%b %d} | {r.note} |" for r in run.refits]
    lines += ["", "## Stop rules", ""]
    events = [f"- {season}: {e}" for season, run in bt.runs.items() for e in run.events]
    lines += events or ["Neither stop rule fired."]
    lines += [""]
    lines += _luck(bt)
    if charts:
        lines += ["## Bankroll", ""]
        lines += [f"![Bankroll through {season}]({name})" for season, name in charts.items()]
        lines += [""]
    lines += [
        "## Honest notes", "",
        "- One season with odds (until the paid month) is far too little to prove anything; the paper test decides.",
        "- 2025's \"3 PM\" price is the free set's opening consensus, which may have been posted a day or more before "
        "the game. The real 3 PM price knows a little more.",
        "- The backtest assumes each pick was bet at exactly the price shown, at 3 PM, with no limits.",
        "- Its leans and bets stay in this report; the gate counts them only as a rehearsal, never as paper-test "
        "results.", "",
    ]
    return "\n".join(lines)


def bets_csv(bt: Backtest) -> str:
    """Every replayed bet, one row each, for checking by hand."""
    rows = ["season,us_date,kind,game_id,side,chance,price,edge,stake,won,profit,clv"]
    for season, run in bt.runs.items():
        for b in [*run.singles, *run.parlays]:
            rows.append(f"{season},{b.us_date},{b.kind},{b.game_id},{b.side},{b.chance:.4f},{b.price:.4f},"
                        f"{b.edge:.4f},{b.stake},{int(b.won)},{b.profit:.2f},"
                        f"{'' if b.clv is None else f'{b.clv:.4f}'}")
    return "\n".join(rows) + "\n"
