"""python manage.py daily: the 3 PM job. Today's games, odds and model chances become picks and leans.

    python manage.py daily                    today's slate (Task Scheduler runs it at 3:00 PM Manila)
    python manage.py daily --date 2026-06-15  replay a past day into data/replay.db

In order:

1. If this date's picks were already made, show them again and stop: a second run changes nothing.
2. The health check (live only): a broken source turns off the picks that need it.
3. The day's games and probable starters from MLB. A game gets a pick or a lean only if it
   hasn't started and both starters are announced.
4. The weather forecast for each of those games.
5. One odds call for the whole slate (2 credits), or the stored odds in a replay.
6. Features and chances from the frozen model, made as of 3 PM from games finished before today.
7. The blend, the money rules (src/betting/rules.py) and the shadow leans.
8. Everything saved in one go, with a snapshot of each pick's, price check's and lean's
   features, odds and model version.

Phase 7 sends the result to Telegram; Phase 6 prints it and saves it.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from src.betting.blend import BlendWeights
from src.betting.edge import Offer
from src.betting.leans import Lean, find_leans
from src.betting.rules import DayPlan, plan_day
from src.config import ConfigError
from src.data.errors import DataError
from src.data.fetch import FetchError
from src.data.health import ALL_MARKETS, picks_blocked
from src.data.odds_live import LiveOddsError, Quote, Taken, load_budget
from src.data.starters_live import SlateGame, save_slate, season_teams
from src.db import ModelPrediction, ShadowLean
from src.features.build import Names
from src.features.timeline import WeatherInfo, load_history
from src.model.dataset import MONEYLINE
from src.model.explain import GameNames
from src.model.predict import LivePredictions, predict_games
from src.model.registry import Entry, Registry
from src.pipeline.alerts import deadline
from src.pipeline.closing import outside_window
from src.pipeline.ledger import ledger_now
from src.pipeline.sources import Job
from src.pipeline.tables import OPEN, PICK, PRICE_CHECK, DayRun, OddsCall, Parlay, Pick, Snapshot
from src.timeutil import format_manila, prediction_moment

SIDES = ("home", "away")


class DailyError(DataError):
    """The daily job can't run for this date. The message says why."""


@dataclass
class Daily:
    """What one run of the daily job did."""

    day: date
    status: str  # picks, no_picks, no_games, paused or blocked
    text: str  # the report, as printed
    already: bool = False  # an earlier run had already made this date's picks
    picks: int = 0
    price_checks: int = 0
    leans: int = 0

    def summary(self) -> str:
        if self.already:
            return f"{self.day}: already made earlier ({self.status}); nothing changed"
        return (f"{self.day}: {self.status}, {self.picks} picks, {self.price_checks} price checks, "
                f"{self.leans} leans logged")


@dataclass
class Considered:
    """The games the day's picks could come from, and the ones left out with the reason."""

    eligible: list[SlateGame] = field(default_factory=list)
    left_out: list[tuple[SlateGame, str]] = field(default_factory=list)


def consider(games: Sequence[SlateGame], now: datetime) -> Considered:
    out = Considered()
    for game in games:
        if not game.played:
            out.left_out.append((game, f"MLB lists it as {game.state}"))
        elif game.state != "scheduled" or game.first_pitch_utc is None or game.first_pitch_utc <= now:
            out.left_out.append((game, "it has already started" if game.first_pitch_utc else "no start time yet"))
        elif not game.starters_known:
            missing = [s for s in ("away", "home") if game.starter(s) is None]
            why = f"the {missing[0]} starter isn't" if len(missing) == 1 else "neither starter is"
            out.left_out.append((game, f"{why} announced yet"))
        else:
            out.eligible.append(game)
    return out


def choose_model(registry: Registry, market: str = MONEYLINE) -> tuple[Entry | None, str | None]:
    """The live model, or (before any is live) the newest candidate with a warning."""
    live = registry.live(market)
    if live is not None:
        return live, None
    latest = registry.latest(market)
    if latest is not None:
        return latest, (f"No model is live yet, so the newest candidate {latest.version} made these chances. "
                        f"Before the paper test starts, make it live: python manage.py promote {latest.version}")
    return None, "No saved model yet, so no chances: train one with python manage.py train"


Predictor = Callable[[Job, Entry, list[SlateGame], dict[str, WeatherInfo]], LivePredictions]


def model_predictions(job: Job, entry: Entry, games: list[SlateGame],
                      weather: dict[str, WeatherInfo]) -> LivePredictions:
    """The frozen model's chances for these games, from the whole history in data/mlb.db."""
    results, lookups = load_history(job.dbs.history)
    lookups.weather.update(weather)
    names = Names.load(job.dbs.history)
    with Session(job.dbs.history) as session:
        teams = season_teams(session, games[0].season)
    infos = [g.info(teams.leagues.get(g.home_team_id)) for g in games]
    who = {g.game_id: GameNames({"away": team_name(teams.names, g.away_team_id),
                                 "home": team_name(teams.names, g.home_team_id)},
                                {side: starter_name(names, g, side) for side in ("away", "home")}) for g in games}
    return predict_games(job.settings, results, lookups, job.registry, entry, infos, who)


def team_name(names: dict[int, str], team_id: int) -> str:
    return names.get(team_id, f"team {team_id}")


def starter_name(names: Names, game: SlateGame, side: str) -> str:
    player = game.starter(side)
    stored = names.players.get(player) if player is not None else None
    return stored or game.starter_name(side) or "the starter"


# ---------------------------------------------------------------- the job


def run_daily(job: Job, day: date, now: datetime, predict: Predictor = model_predictions) -> Daily:
    """Make (or show again) one US date's picks, price checks and leans."""
    settings = job.settings
    with Session(job.dbs.live) as live, live.begin():
        saved = live.get(DayRun, day)
        if saved is not None and saved.status != "blocked":
            again = ("These picks were already made by an earlier run; this run changed nothing. "
                     "Here they are again.\n\n")
            return Daily(day, saved.status, again + render_day(job, day), already=True, picks=saved.picks,
                         price_checks=saved.price_checks, leans=saved.leans)
        if saved is not None:  # a day a broken source blocked made no picks or leans: try again
            live.delete(saved)
    notes: list[str] = []
    blocked = health_blocks(job, day)

    games, slate_notes = job.sources.slate(day, now)
    notes += slate_notes
    with Session(job.dbs.live) as live, live.begin():
        save_slate(live, games, now)
    if not games:
        _save_day(job, day, now, "no_games", None, games, notes=["MLB lists no games on this date"])
        return Daily(day, "no_games", render_day(job, day))

    considered = consider(games, now)
    if not job.replay:
        notes += outside_window(considered.eligible, day, settings)
    entry, warning = choose_model(job.registry)
    if warning:
        notes.append(warning)
    if entry is not None:
        _exam_lock(job, entry, day)
        if job.replay and entry.trained_through >= day.isoformat():
            notes.append(f"Model {entry.version} trained on games up to {entry.trained_through}, so it has seen this "
                         "day's games: this replay shows the jobs working, not the model's edge.")

    try:
        with Session(job.dbs.live) as live, live.begin():
            weather, weather_notes = job.sources.weather(live, day, considered.eligible, now)
    except (FetchError, DataError) as err:  # the moneyline model doesn't use weather, so its picks carry on
        weather, weather_notes = {}, [f"No weather forecast ({err}); totals would be off, moneyline carries on"]
    notes += weather_notes

    taken = _odds_3pm(job, day, now, [g for g in games if g.played])
    if taken.refused:
        notes.append(f"No odds: {taken.refused}")
    quotes = {(q.game_id, q.market): q for q in (taken.reading.quotes if taken.reading else [])}

    predictions = None
    if entry is not None and considered.eligible:
        predictions = predict(job, entry, considered.eligible, weather)
    offers, priced = _offers(job, day, considered, predictions, quotes)

    with Session(job.dbs.live) as live:
        ledger = ledger_now(live, settings, until=now)
    state = ledger.state(blocked)
    plan = plan_day(offers, settings, state)
    leans = find_leans(offers, settings.money.lean_min_gap) if MONEYLINE not in blocked else []

    status = _status(plan, blocked, entry, quotes, considered, predictions)
    _save_day(job, day, now, status, entry, games, considered=considered, predictions=predictions, plan=plan,
              leans=leans, quotes=quotes, call=taken.call, weather=weather, notes=notes, blocked=blocked,
              priced=priced)
    return Daily(day, status, render_day(job, day), picks=len(plan.picks), price_checks=len(plan.price_checks),
                 leans=len(leans))


def health_blocks(job: Job, day: date) -> dict[str, str]:
    """The markets the health check turned off, with why (live only: a past day's health can't be checked)."""
    if job.replay:
        return {}
    job.sources.health(job.dbs.live, job.dbs.live_path, day)
    blocked: dict[str, str] = {}
    with Session(job.dbs.live) as live:
        for market in ALL_MARKETS:
            found = picks_blocked(live, market)
            if found:
                blocked[market] = "; ".join(f"{i.source}: {i.detail}" for i in found)
    return blocked


def _exam_lock(job: Job, entry: Entry, day: date) -> None:
    exam = job.settings.success.final_exam_season
    if day.year == exam and not job.registry.final_exam_done(entry.market):
        raise DailyError(f"{exam} is the final exam: no model may see it until python manage.py train --final has "
                         f"run, so a replay of a {exam} day has to wait.")


def _odds_3pm(job: Job, day: date, now: datetime, games: list[SlateGame]) -> Taken:
    """One call for every game from now to the end of the slate (07:00 UTC the next day)."""
    try:
        with Session(job.dbs.live) as live, live.begin():
            taken = job.sources.odds(live, kind="3pm", day=day, now=now, games=games, start=now,
                                     end=prediction_moment(day + timedelta(days=1)))
            if taken.call is not None:
                live.flush()
                live.expunge(taken.call)
            return taken
    except (FetchError, LiveOddsError, ConfigError) as err:
        return Taken(refused=f"The Odds API didn't answer ({err})")


def _offers(job: Job, day: date, considered: Considered, predictions: LivePredictions | None,
            quotes: dict[tuple[str, str], Quote]) -> tuple[list[Offer], set[str]]:
    """Both sides of each game with a model chance and a 3 PM market price, blended."""
    if predictions is None:
        return [], set()
    weights = BlendWeights.from_settings(job.settings)
    worse_by = job.settings.money.reference_odds_worse_by
    offers, priced = [], set()
    for game in considered.eligible:
        prediction = predictions.predictions.get(game.game_id)
        quote = quotes.get((game.game_id, MONEYLINE))
        if prediction is None or quote is None or quote.home_chance is None or None in (quote.home_price,
                                                                                         quote.away_price):
            continue
        priced.add(game.game_id)
        blend_home = float(weights.home_chance(quote.home_chance, prediction.home_chance))
        for side in SIDES:
            chance = blend_home if side == "home" else 1 - blend_home
            offers.append(Offer(game.game_id, day, MONEYLINE, side, chance, prediction.chance(side),
                                float(quote.chance(side)), float(quote.price(side)), worse_by,
                                first_pitch=game.first_pitch_utc, starters_known=game.starters_known,
                                label=pick_label(prediction.names.teams, side, game.game_number)))
    return offers, priced


def pick_reasons(model_reasons: Sequence[str], offer: Offer, team: str, most: int = 3) -> list[str]:
    """2 or 3 plain-English reasons: the model's strongest first, then what the numbers say if it gave fewer than 2.

    The model's reasons name the features that pushed its chance toward this side. A pick can come mostly
    from the starting point (home field) or from the blend, so the numbers fill in when there are fewer than 2.
    """
    out = list(model_reasons[:most])
    pays = "pays more than" if offer.edge > 0 else "pays less than"
    for line in (f"The model gives {team} {offer.model_chance:.0%}, the market {offer.market_chance:.0%}.",
                 f"At {offer.price:.2f} the bet {pays} its {offer.chance:.1%} chance needs ({1 / offer.chance:.2f})."):
        if len(out) >= 2:
            break
        out.append(line)
    return out


def pick_label(teams: dict[str, str] | Any, side: str, game_number: int = 0) -> str:
    """Like "Atlanta Braves to win vs New York Mets" (home) or "New York Mets to win at Atlanta Braves" (away).

    A doubleheader's games add "(game 1)" or "(game 2)", so two picks on the same teams can be told apart.
    """
    other = "away" if side == "home" else "home"
    label = f"{teams[side]} to win {'vs' if side == 'home' else 'at'} {teams[other]}"
    return f"{label} (game {game_number})" if game_number else label


def _status(plan: DayPlan, blocked: dict[str, str], entry: Entry | None, quotes: dict[tuple[str, str], Quote],
            considered: Considered, predictions: LivePredictions | None) -> str:
    if plan.paused:
        return "paused"
    if plan.picks:
        return "picks"
    if MONEYLINE in blocked or entry is None or (considered.eligible and not quotes):
        return "blocked"
    return "no_picks"


# ---------------------------------------------------------------- saving


def _save_day(job: Job, day: date, now: datetime, status: str, entry: Entry | None, games: Sequence[SlateGame], *,
              considered: Considered | None = None, predictions: LivePredictions | None = None,
              plan: DayPlan | None = None, leans: Sequence[Lean] = (),
              quotes: dict[tuple[str, str], Quote] | None = None, call: OddsCall | None = None,
              weather: dict[str, WeatherInfo] | None = None,
              notes: Sequence[str] = (), blocked: dict[str, str] | None = None, priced: set[str] | None = None) -> None:
    """Save the day in one transaction: a stop halfway leaves nothing behind, and a repeat changes nothing."""
    settings = job.settings
    quotes = quotes or {}
    lines = list(notes)
    for market, why in (blocked or {}).items():
        lines.append(f"{market} picks are off: {why}")
    if plan is not None and plan.paused:
        lines.append(f"Picks are paused: {plan.paused}")
    if considered is not None:
        lines += [f"{g.game_id} left out: {why}" for g, why in considered.left_out]
        if predictions is not None:
            lines += [f"{g.game_id} left out: no 3 PM odds for it" for g in considered.eligible
                      if g.game_id not in (priced or set())]
    with Session(job.dbs.live) as live, live.begin():
        live.add(DayRun(us_date=day, made_at=now, status=status, model_version=entry.version if entry else None,
                        games=len(games), predicted=len(predictions.predictions) if predictions else 0,
                        picks=len(plan.picks) if plan else 0, price_checks=len(plan.price_checks) if plan else 0,
                        leans=len(leans), parlay=bool(plan and plan.parlay), on_time=now <= deadline(day, settings),
                        note="\n".join(lines) or None))
        if predictions is not None:
            _save_predictions(live, predictions, "replay" if job.replay else "3pm", now)
        if plan is None or predictions is None or entry is None:
            return
        by_game = {g.game_id: g for g in games}
        saved: dict[tuple[str, str], Pick] = {}
        min_edge = settings.money.min_edge
        rows = [(p.offer, PICK, p.stake) for p in plan.picks] + [(c.offer, PRICE_CHECK, 0) for c in plan.price_checks]
        for number, (offer, kind, stake) in enumerate(rows, start=1):
            game = by_game[offer.game_id]
            prediction = predictions.predictions[offer.game_id]
            pick = Pick(us_date=day, number=number, kind=kind, game_id=offer.game_id, market=offer.market,
                        side=offer.side, line=None, label=offer.label[:80], model_version=entry.version,
                        model_chance=offer.model_chance, market_chance=offer.market_chance, chance=offer.chance,
                        reference_price=offer.reference_price, worse_by=offer.worse_by, book_price=None,
                        price=offer.price, edge=offer.edge, min_odds=offer.min_odds(min_edge), stake=stake,
                        first_pitch_utc=game.first_pitch_utc, away_starter_id=game.away_probable_id,
                        home_starter_id=game.home_probable_id,
                        reasons=json.dumps(pick_reasons(prediction.reasons[offer.side], offer,
                                                        prediction.names.teams[offer.side])),
                        state=OPEN, made_at=now)
            live.add(pick)
            saved[(offer.game_id, offer.side)] = pick
        live.flush()
        if plan.parlay is not None:
            legs = [saved[(leg.game_id, leg.side)].id for leg in plan.parlay.legs]
            live.add(Parlay(us_date=day, legs=json.dumps(legs), price=plan.parlay.price, chance=plan.parlay.chance,
                            edge=plan.parlay.edge, stake=plan.parlay.stake, made_at=now))
        if leans:
            live.execute(insert(ShadowLean).on_conflict_do_nothing(), [
                {"game_id": x.game_id, "us_date": x.us_date, "market": x.market, "side": x.side,
                 "model_version": entry.version, "model_chance": x.model_chance, "market_3pm": x.market_3pm,
                 "market_close": None, "clv": None, "made_at": now, "closed_at": None} for x in leans])
        snap_games = {g for g, _ in saved} | {x.game_id for x in leans}
        weights = BlendWeights.from_settings(settings)
        for game_id in sorted(snap_games):
            game = by_game[game_id]
            quote = quotes.get((game_id, MONEYLINE))
            prediction = predictions.predictions[game_id]
            detail = {
                "first_pitch_utc": game.first_pitch_utc.isoformat() if game.first_pitch_utc else None,
                "starters": {side: {"id": game.starter(side), "name": prediction.names.starters[side]}
                             for side in ("away", "home")},
                "teams": dict(prediction.names.teams),
                "model_home_chance": prediction.home_chance, "market_home_chance": quote.home_chance if quote else None,
                "blend": {"intercept": weights.intercept, "market_weight": weights.market_weight,
                          "model_weight": weights.model_weight},
                "weather": _weather_dict((weather or {}).get(game_id)),
                "trained_through": entry.trained_through,
            }
            odds = {"call_id": call.id if call else None,
                    "taken_at": call.taken_at.isoformat() if call else None,
                    "source": call.source if call else None,
                    "quotes": [q.as_dict() for (gid, _), q in sorted(quotes.items()) if gid == game_id]}
            live.add(Snapshot(us_date=day, game_id=game_id, market=MONEYLINE, model_version=entry.version,
                              feature_version=predictions.feature_version, made_at=now,
                              features=json.dumps(predictions.features[game_id], sort_keys=True),
                              odds=json.dumps(odds, sort_keys=True), detail=json.dumps(detail, sort_keys=True)))


def _save_predictions(live: Session, predictions: LivePredictions, kind: str, now: datetime) -> None:
    rows = [{"game_id": p.game_id, "us_date": p.us_date, "market": predictions.entry.market,
             "model_version": p.version, "home_chance": p.home_chance, "kind": kind, "made_at": now,
             "reasons": json.dumps(p.reasons)} for p in predictions.predictions.values()]
    if rows:
        live.execute(insert(ModelPrediction).on_conflict_do_nothing(), rows)


def _weather_dict(info: WeatherInfo | None) -> dict[str, Any] | None:
    if info is None:
        return None
    return {"roof": info.roof, "temperature_c": info.temperature_c, "wind_out_kmh": info.wind_out_kmh,
            "precip_mm": info.precip_mm}


# ---------------------------------------------------------------- the report


def _pct(value: float) -> str:
    return f"{value:.1%}"


def render_day(job: Job, day: date) -> str:
    """The day's picks, price checks, parlay and leans as saved, in plain words with Manila times."""
    settings = job.settings
    with Session(job.dbs.live) as live:
        run = live.get(DayRun, day)
        picks = list(live.scalars(select(Pick).where(Pick.us_date == day).order_by(Pick.number)))
        parlay = live.scalars(select(Parlay).where(Parlay.us_date == day)).first()
        budget = None if job.replay else load_budget(live, settings, run.made_at.date() if run else day)
    if run is None:
        return f"No daily run saved for {day}."
    title = "Replay of" if job.replay else "Picks for"
    lines = [f"{title} US date {day:%a %d %b %Y}, made {format_manila(run.made_at)} Manila"
             + ("" if run.on_time else " (after the 3:30 PM deadline)"),
             f"Model {run.model_version or 'none'}; {run.games} games, {run.predicted} with a model chance.", ""]
    strong = [p for p in picks if p.kind == PICK]
    checks = [p for p in picks if p.kind == PRICE_CHECK]
    if run.status == "paused":
        lines.append("Picks are paused today (see the notes below).")
    elif run.status == "no_games":
        lines.append("No games today.")
    elif not strong:
        lines.append("No strong picks today. That's a good result: no side beats the market by "
                     f"{settings.money.min_edge:.0%} at the price we can get.")
    if strong:
        lines.append(f"Strong picks ({len(strong)}):")
        lines += [line for p in strong for line in _pick_lines(p)]
    if checks:
        lines += ["", f"Price checks ({len(checks)}): worth a bet only if your book pays at least the odds shown. "
                      "Log your book's price with: python manage.py odds NUMBER PRICE"]
        lines += [line for p in checks for line in _pick_lines(p)]
    if parlay is not None:
        legs = {p.id: p for p in picks}
        names = " + ".join(legs[i].label for i in json.loads(parlay.legs) if i in legs)
        lines += ["", f"Parlay: {names} at {parlay.price:.2f}, stake {parlay.stake:,} PHP (tracked apart from the "
                      "singles)."]
    lines += ["", f"Shadow leans logged: {run.leans} (never sent; they test the model against the closing line)."]
    if budget is not None:
        lines.append(f"Odds credits: {budget.describe()}.")
    if run.note:
        lines += ["", "Notes:"] + [f"- {n}" for n in run.note.splitlines()]
    return "\n".join(lines)


def _pick_lines(pick: Pick) -> list[str]:
    first = format_manila(pick.first_pitch_utc) if pick.first_pitch_utc else "time to be set"
    lines = [f" {pick.number}. {pick.label}, first pitch {first} (Manila)"]
    if pick.book_price is not None:
        priced = f"your book's {pick.book_price:.2f}"
    else:
        priced = f"the median book's {pick.reference_price:.2f} made {pick.worse_by:.0%} worse"
    if pick.kind == PICK:
        lines.append(f"    Stake {pick.stake:,} PHP. Take it at {pick.min_odds:.2f} or better. Price used: "
                     f"{pick.price:.2f}, {priced} (edge {pick.edge:+.1%}).")
    else:
        lines.append(f"    Worth a bet only at {pick.min_odds:.2f} or better. Price used: {pick.price:.2f}, {priced} "
                     f"(edge {pick.edge:+.1%}).")
    lines.append(f"    Chances: blended {_pct(pick.chance)}, model {_pct(pick.model_chance)}, market "
                 f"{_pct(pick.market_chance)}.")
    for reason in json.loads(pick.reasons or "[]"):
        lines.append(f"    - {reason}")
    if pick.state != OPEN:
        lines.append(f"    Now: {pick.state.replace('_', ' ')}" + (f" ({pick.state_note})" if pick.state_note else ""))
    return lines
