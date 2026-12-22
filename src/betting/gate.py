"""The go-live gate: four strict bars from the Brief's success criteria, all of which must pass.

    (a) shadow leans: average CLV above zero, with its whole 95% range above zero
    (b) my book's logged prices: average CLV above zero, with its whole 95% range above zero,
        over at least 100 prices
    (c) over all games, the model's average chance for the side it favors is within 3 points
        of how often that side won
    (d) picks or "no picks" by 3:30 PM on at least 95% of game days, closing prices for at
        least 90% of games, and no data incident in the last 14 days

It prints PASS only when all four pass, else NOT YET. Profit is shown with its range but never
decides. I make the final call. Until the paper test has data, the gate runs on the newest
backtest, where (b), the on-time share and the incidents can't be measured, so it says NOT YET
by design: only the paper test can pass it.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from src.betting.backtest import Backtest, Calibration
from src.model.metrics import Range, bootstrap_mean

PASS, NOT_YET = "PASS", "NOT YET"
DASH = "\u2013"  # an en dash, for an empty range
RETHINK = ("Work down the stop-and-rethink list in Part C of docs/master-prompt.md (\"If the gate says NOT YET: stop "
           "and rethink\"). Never extend the test with the same model, and never lower a bar to pass.")


@dataclass(frozen=True)
class Bar:
    key: str  # a, b, c or d
    name: str
    number: str  # the measured number, in plain words
    spread: str  # its 95% range, or a dash
    bar: str  # what passing needs
    passed: bool | None  # None: this data can't measure it, which counts as not passed

    @property
    def mark(self) -> str:
        return "pass" if self.passed else ("can't measure here" if self.passed is None else "fail")


@dataclass
class GateData:
    """What the gate needs, from a backtest or (Phase 6 on) from the paper test."""

    source: str  # like "the 2025 backtest (a rehearsal: only the paper test can pass)"
    lean_clvs: Sequence[float]
    book_clvs: Sequence[float] | None  # CLV at my book's logged prices; None when there can't be any
    calibration: Calibration
    game_days: int
    on_time_days: int | None  # days with picks or "no picks" by 3:30 PM; None when it can't be measured
    games: int
    games_with_close: int
    incidents: int | None  # data incidents in the last 14 days; None when it can't be measured
    units: Sequence[float] = field(default_factory=list)  # each pick's profit per peso staked


@dataclass
class GateResult:
    data: GateData
    bars: list[Bar]
    profit: Range
    bug_check: float  # success.bug_check_profit

    @property
    def verdict(self) -> str:
        return PASS if all(b.passed for b in self.bars) else NOT_YET

    def render(self) -> str:
        lines = [f"Go-live gate on {self.data.source}: {self.verdict}", ""]
        for b in self.bars:
            lines += [f"({b.key}) {b.name}: {b.mark.upper()}",
                      f"    number: {b.number}",
                      f"    95% range: {b.spread}",
                      f"    bar: {b.bar}", ""]
        p = self.profit
        if p.count:
            lines.append(f"Profit (shown, never decides): ROI {p.mean:+.1%} over {p.count} picks, likely between "
                         f"{p.low:+.1%} and {p.high:+.1%}.")
            if p.mean < self.bug_check:
                lines.append(f"ROI is worse than {self.bug_check:.0%}: look for a bug before anything else.")
        else:
            lines.append("Profit (shown, never decides): no picks to measure.")
        lines.append("")
        if self.verdict == PASS:
            lines.append("Every bar passed. You make the final call: real money only if you agree after reading this.")
            return "\n".join(lines) + "\n"
        failed = " and ".join(f"({b.key})" for b in self.bars if b.passed is False)
        unmeasured = " and ".join(f"({b.key})" for b in self.bars if b.passed is None)
        if failed:
            lines.append(f"NOT YET: {failed} did not pass. {RETHINK}")
        if unmeasured:
            lines.append(f"NOT YET: {unmeasured} can't be measured on this data; only the paper test can pass "
                         "the gate.")
        lines.append("You make the final call.")
        return "\n".join(lines) + "\n"


def _clv_bar(key: str, name: str, values: Sequence[float] | None, level: float, minimum: int, unit: str) -> Bar:
    need = "average above 0 with its whole 95% range above 0" + (f", over at least {minimum} prices" if minimum else "")
    if values is None:
        return Bar(key, name, "none: a backtest has no prices typed in from my book", DASH, need, None)
    r = bootstrap_mean(np.asarray(values, dtype=float), level)
    if r.count == 0:
        return Bar(key, name, "none yet", DASH, need, False)
    scale, suffix = (100, " points") if unit == "points" else (100, "%")
    number = f"{r.mean * scale:+.2f}{suffix} over {r.count:,} " + ("leans" if key == "a" else "prices")
    spread = f"{r.low * scale:+.2f}{suffix} to {r.high * scale:+.2f}{suffix}"
    return Bar(key, name, number, spread, need, r.low > 0 and r.mean > 0 and r.count >= minimum)


def evaluate(data: GateData, settings: Any) -> GateResult:
    s = settings.success
    level = s.confidence_level
    cal = data.calibration
    gap_ok = cal.games > 0 and math.isfinite(cal.gap) and cal.gap <= s.max_calibration_gap + 1e-12
    calibration_bar = Bar(
        "c", "honest chances", f"the model gave its favored side {cal.predicted:.1%} on average; that side won "
        f"{cal.actual:.1%} of {cal.games:,} games (a gap of {cal.gap * 100:.1f} points)", DASH,
        f"a gap of at most {s.max_calibration_gap * 100:.0f} points", gap_ok)
    on_time = None if data.on_time_days is None else data.on_time_days / max(data.game_days, 1)
    closes = data.games_with_close / max(data.games, 1)
    parts = [
        f"on-time runs can't be measured here ({data.game_days} game days)" if on_time is None else
        f"on time on {on_time:.0%} of {data.game_days} game days",
        f"closing prices for {closes:.0%} of {data.games:,} games",
        "data incidents in the last 14 days: " + ("can't measure here" if data.incidents is None
                                                  else f"{data.incidents}"),
    ]
    ops_ok: bool | None = None  # None: a backtest can't measure on-time runs or incidents
    if on_time is not None and data.incidents is not None:
        ops_ok = (on_time >= s.min_on_time_share and closes >= s.min_closing_price_share
                  and data.incidents == 0)
    operations = Bar("d", "the system ran reliably", "; ".join(parts), DASH,
                     f"on time on at least {s.min_on_time_share:.0%} of game days, closing prices for at least "
                     f"{s.min_closing_price_share:.0%} of games, and no data incident in the last "
                     f"{s.incident_free_days} days", ops_ok)
    bars = [
        _clv_bar("a", "shadow leans beat the 3 PM market", data.lean_clvs, level, 0, "points"),
        _clv_bar("b", "my book's prices beat the close", data.book_clvs, level, s.min_logged_prices, "percent"),
        calibration_bar,
        operations,
    ]
    return GateResult(data, bars, bootstrap_mean(np.asarray(data.units, dtype=float), level), s.bug_check_profit)


def from_backtest(bt: Backtest) -> GateData:
    """The gate's inputs from a backtest: a rehearsal, since a replay can't have my book's prices or on-time runs."""
    runs = bt.runs.values()
    seasons = ", ".join(map(str, bt.runs)) or "no season"
    return GateData(
        source=f"the {seasons} backtest (a rehearsal: only the paper test can pass the gate)",
        lean_clvs=[x.clv for x in bt.leans if x.clv is not None],
        book_clvs=None,
        calibration=bt.calibration,
        game_days=sum(len(r.days) for r in runs),
        on_time_days=None,
        games=sum(r.games for r in runs),
        games_with_close=sum(r.games_with_close for r in runs),
        incidents=None,
        units=[b.units for b in bt.singles],
    )
