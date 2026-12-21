"""What each feature is: its name, its meaning, why it's known in time, and the sentence a pick's reasons use.

Every feature group lists its features here as Feature entries. The features table's
columns, the data dictionary and the pick reasons (Phase 4) all come from these lists, so
a feature can't exist without its plain-English explanation.

A name with {side} is made twice, once for each team: away_... and home_....
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

BOTH_MARKETS = ("moneyline", "total")
TOTALS_ONLY = ("total",)

# How a value is shown in a reason: share -> "27%", rate -> ".315", signed -> "+0.56", flag -> yes/no ...
KINDS = ("share", "rate", "number", "signed", "count", "flag", "days", "rating", "factor", "temperature", "speed",
         "rain", "feet", "hours")


@dataclass(frozen=True)
class Feature:
    """One model input, explained."""

    name: str  # like {side}_sp_k_rate_l5
    meaning: str  # one plain sentence for the data dictionary
    known_because: str  # why it's known by 07:00 UTC on the game's US date
    reason: str  # the sentence a pick's reasons use: {team}, {opponent}, {starter} and {value} are filled in
    kind: str = "number"
    markets: tuple[str, ...] = BOTH_MARKETS

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"Feature {self.name}: unknown kind {self.kind!r}")

    @property
    def per_side(self) -> bool:
        return "{side}" in self.name

    def columns(self) -> list[str]:
        """The feature's column names: one, or away_... and home_...."""
        if self.per_side:
            return [self.name.format(side=side) for side in ("away", "home")]
        return [self.name]

    def column(self, side: str | None = None) -> str:
        return self.name.format(side=side) if self.per_side else self.name


def columns(features: Iterable[Feature]) -> list[str]:
    return [name for feature in features for name in feature.columns()]


def show(kind: str, value: float | None) -> str:
    """A value the way a person reads it: 0.271 share -> 27%, 0.315 rate -> .315, 1 flag -> yes."""
    if value is None:
        return "unknown"
    if kind == "share":
        return f"{value:.0%}"
    if kind == "rate":
        return f"{value:.3f}".lstrip("0") if 0 <= value < 1 else f"{value:.3f}"
    if kind == "flag":
        return "yes" if value else "no"
    if kind in ("count", "days", "feet"):
        return f"{value:,.0f}"
    if kind == "rating":
        return f"{value:.0f}"
    if kind == "factor":
        return f"{value:.2f}"
    if kind == "temperature":
        return f"{value:.0f} °C"
    if kind == "speed":
        return f"{abs(value):.0f} km/h {'out' if value >= 0 else 'in'}"
    if kind == "rain":
        return f"{value:.1f} mm"
    if kind == "signed":
        return f"{value:+.2f}"
    if kind == "hours":
        return f"{value:+.0f} h"
    return f"{value:.2f}"
