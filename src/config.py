"""Load Project PS5's settings and secrets.

Settings come from config/settings.toml and secrets from config/secrets.toml, which is
git-ignored. An environment variable named PS5_ plus the section and key in capitals
(for example PS5_MONEY_MIN_EDGE) overrides either one, for the cloud later.

Secret values are never printed. Code asks for one with secrets.require(), and the
doctor only reports whether each secret is present.
"""

from __future__ import annotations

import copy
import os
import tomllib
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SETTINGS_FILE = "config/settings.toml"
SECRETS_FILE = "config/secrets.toml"
SECRETS_EXAMPLE_FILE = "config/secrets.example.toml"
ENV_PREFIX = "PS5_"
TOOL_ENV_VARS = {"PS5_NO_VENV_SWITCH"}  # switches for manage.py, not settings
PLACEHOLDER_PREFIX = "PASTE-"  # the example file's fake values start with this


class ConfigError(Exception):
    """A settings or secrets problem, explained in plain English."""


class UnknownSettingError(ConfigError, AttributeError, KeyError):
    """Code asked for a setting that config/settings.toml doesn't have."""

    def __str__(self) -> str:  # KeyError would otherwise wrap the message in quotes
        return str(self.args[0]) if self.args else ""


class MissingSecretError(ConfigError):
    """A secret the code needs isn't in config/secrets.toml or the environment."""


# ---------------------------------------------------------------- settings


class Settings(Mapping[str, Any]):
    """Read-only settings with dot access, like settings.money.min_edge."""

    def __init__(self, values: dict[str, Any], prefix: str = "") -> None:
        self._values = values
        self._prefix = prefix

    def __getitem__(self, key: str) -> Any:
        if key not in self._values:
            name = f"{self._prefix}.{key}" if self._prefix else key
            raise UnknownSettingError(f"There's no setting '{name}' in {SETTINGS_FILE}.")
        value = self._values[key]
        if isinstance(value, dict):
            return Settings(value, f"{self._prefix}.{key}" if self._prefix else key)
        return copy.deepcopy(value)  # a list can't be changed by accident

    def __getattr__(self, key: str) -> Any:
        if key.startswith("_"):
            raise AttributeError(key)
        return self[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._values)

    def __len__(self) -> int:
        return len(self._values)

    def __repr__(self) -> str:
        return f"Settings({self._prefix or 'all'}: {len(flatten(self._values))} values)"

    def get_path(self, dotted: str) -> Any:
        """Look up a setting by its full name, like 'money.stops.max_drawdown'."""
        value: Any = self
        for part in dotted.split("."):
            if not isinstance(value, Settings):
                raise UnknownSettingError(f"There's no setting '{dotted}' in {SETTINGS_FILE}.")
            value = value[part]
        return value

    def flat(self) -> dict[str, Any]:
        """Every setting as {'section.key': value}."""
        return {".".join(path): value for path, value in flatten(self._values).items()}


def flatten(values: Mapping[str, Any], prefix: tuple[str, ...] = ()) -> dict[tuple[str, ...], Any]:
    """Turn nested sections into {('money', 'min_edge'): 0.03, ...}."""
    flat: dict[tuple[str, ...], Any] = {}
    for key, value in values.items():
        path = (*prefix, key)
        if isinstance(value, Mapping):
            flat.update(flatten(value, path))
        else:
            flat[path] = value
    return flat


def env_var_name(path: tuple[str, ...] | str) -> str:
    """The environment variable that overrides a setting or secret: PS5_MONEY_MIN_EDGE."""
    parts = path.split(".") if isinstance(path, str) else path
    return ENV_PREFIX + "_".join(part.upper() for part in parts)


def _env_names(flat: Mapping[tuple[str, ...], Any], label: str) -> dict[str, tuple[str, ...]]:
    names: dict[str, tuple[str, ...]] = {}
    for path in flat:
        name = env_var_name(path)
        if name in names:
            raise ConfigError(
                f"Two {label} share the environment variable {name}: "
                f"{'.'.join(names[name])} and {'.'.join(path)}. Rename one of them."
            )
        names[name] = path
    return names


def _read_toml(path: Path, label: str, fix: str) -> dict[str, Any]:
    """Read a TOML file, with a plain-English error that never shows the file's contents."""
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise ConfigError(
            f"{label} was saved as UTF-16. In VS Code, click the encoding in the bottom bar, "
            "choose 'Save with Encoding' and pick UTF-8."
        )
    try:
        return tomllib.loads(raw.decode("utf-8-sig"))  # utf-8-sig drops a Notepad byte-order mark
    except UnicodeDecodeError:
        raise ConfigError(f"{label} isn't saved as UTF-8 text. Save it as UTF-8 in VS Code.") from None
    except tomllib.TOMLDecodeError as err:
        raise ConfigError(f"{label} has a typo: {err}. {fix}") from None


def _convert(raw: str, default: Any, name: str) -> Any:
    """Turn an environment variable's text into the same type as the setting it overrides."""
    try:
        if isinstance(default, bool):  # check bool before int: True is also an int
            word = raw.strip().lower()
            if word in {"true", "1", "yes", "on"}:
                return True
            if word in {"false", "0", "no", "off"}:
                return False
            raise ValueError(raw)
        if isinstance(default, int):
            return int(raw)
        if isinstance(default, float):
            return float(raw)
        if isinstance(default, list):
            value = tomllib.loads(f"value = {raw}")["value"]
            if not isinstance(value, list):
                raise ValueError(raw)
            return value
        return raw
    except (ValueError, tomllib.TOMLDecodeError):
        kinds = {bool: "true or false", int: "a whole number", float: "a number", list: "a list like [1, 2]"}
        kind = next((words for typ, words in kinds.items() if isinstance(default, typ)), "text")
        raise ConfigError(f"The environment variable {name}={raw!r} should be {kind}.") from None


def _set_path(values: dict[str, Any], path: tuple[str, ...], value: Any) -> None:
    for part in path[:-1]:
        values = values[part]
    values[path[-1]] = value


def load_settings(root: Path | None = None, environ: Mapping[str, str] | None = None) -> Settings:
    """Read config/settings.toml, apply environment overrides and check the values make sense."""
    root = Path(root) if root else PROJECT_ROOT
    env = os.environ if environ is None else environ
    path = root / SETTINGS_FILE
    if not path.exists():
        raise ConfigError(
            f"{SETTINGS_FILE} is missing. It's part of the repo: run 'git pull', "
            f"or 'git checkout {SETTINGS_FILE}' to get it back."
        )
    values = _read_toml(path, SETTINGS_FILE, f"Fix that line, or run 'git checkout {SETTINGS_FILE}'.")
    flat = flatten(values)
    for name, setting in _env_names(flat, "settings").items():
        if name in env:
            _set_path(values, setting, _convert(env[name], flat[setting], name))
    settings = Settings(values)
    check_settings(settings)
    return settings


def check_settings(settings: Settings) -> None:
    """Catch settings that would break the money rules, like min_edge = 3 instead of 0.03."""
    problems: list[str] = []

    def share(name: str, allow_zero: bool = False) -> None:
        value = settings.get_path(name)
        number = isinstance(value, (int, float)) and not isinstance(value, bool)
        if not number or not (value >= 0 if allow_zero else value > 0) or value > 1:
            low = "from 0" if allow_zero else "above 0"
            problems.append(f"{name} = {value!r} should be a share {low} and at most 1 (0.03 means 3%)")

    def count(name: str) -> None:
        value = settings.get_path(name)
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            problems.append(f"{name} = {value!r} should be a whole number of at least 1")

    def choice(name: str, options: set[str]) -> None:
        value = settings.get_path(name)
        if value not in options:
            problems.append(f"{name} = {value!r} should be one of {sorted(options)}")

    for name in (
        "money.min_edge", "money.max_daily_stake_share", "money.lean_min_gap", "money.fixed_stake_share",
        "money.kelly_fraction", "money.kelly_min_stake_share", "money.kelly_max_stake_share",
        "money.stops.max_drawdown", "money.parlay.stake_share", "success.confidence_level",
        "success.max_calibration_gap", "success.min_on_time_share", "success.min_closing_price_share",
        "model.season_decay",
    ):
        share(name)
    share("money.reference_odds_worse_by", allow_zero=True)  # 0 would mean "no haircut"
    for name in (
        "bankroll.starting_php", "paths.live_db_max_mb", "money.max_picks_per_day", "money.max_picks_per_game",
        "money.price_checks_per_day", "money.stops.max_losing_streak", "money.parlay.max_per_day",
        "money.parlay.min_legs", "money.min_bet_php", "blend.min_games",
        "paper_test.weeks", "success.replay_days", "success.min_seasons_won", "success.totals_min_seasons_won",
        "success.min_logged_prices", "success.incident_free_days", "success.live_clv_window_bets",
        "odds_api.monthly_credit_budget",
        "success.final_exam_season", "model.first_train_season", "model.max_tuning_settings", "model.seed",
        "model.challenger_window_games", "history.first_season", "history.last_season", "downloads.retries",
        "downloads.timeout_seconds", "data_checks.regular_season_games", "data_checks.season_2020_games",
        "data_checks.neutral_site_max_games", "weather.first_season", "weather.game_hours",
        "weather.dome_humidity_pct", "odds_api.history_credit_limit", "odds_api.coverage_check_dates",
        "health.low_odds_credits", "pipeline.closing_every_minutes", "pipeline.closing_waves",
        "pipeline.doubleheader_gap_minutes", "features.recent_starts", "features.opener_max_outs",
        "features.max_rest_days", "features.little_data_bf", "features.game_score_starts", "features.rotation_starts",
        "features.bullpen_days", "features.top_relievers", "features.offense_days", "features.max_team_rest_days",
        "features.park_seasons", "features.early_season_days", "features.late_season_month",
    ):
        count(name)
    for name in ("features.shrink.starter_bf", "features.shrink.bullpen_bf", "features.shrink.team_pa",
                 "features.shrink.team_games", "features.shrink.park_games", "features.shrink.league_bf",
                 "features.rain_cap_mm", "features.elo.k", "features.elo.home_field"):
        value = settings.get_path(name)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            problems.append(f"{name} = {value!r} should be a number of at least 0")
    for name in ("blend.intercept", "blend.market_weight", "blend.model_weight"):
        value = settings.get_path(name)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or abs(value) > 100:
            problems.append(f"{name} = {value!r} should be a number, like 0.25 "
                            "(python manage.py blend --save writes it)")
    share("features.shrink.last_season_carry", allow_zero=True)
    share("features.elo.season_carry", allow_zero=True)
    windows = settings.features.run_diff_games
    if not windows or not all(isinstance(n, int) and not isinstance(n, bool) and n > 0 for n in windows):
        problems.append("features.run_diff_games should be a list of game counts, like [10, 30]")
    if not isinstance(settings.features.elo.margin_of_victory, bool):
        problems.append("features.elo.margin_of_victory should be true or false")
    if not isinstance(settings.blend.home_bonus, bool):
        problems.append("blend.home_bonus should be true or false")
    share("messages.medium_edge")
    share("messages.high_edge")
    medium, high = settings.messages.medium_edge, settings.messages.high_edge
    if isinstance(medium, (int, float)) and isinstance(high, (int, float)) and not medium < high:
        problems.append(f"messages.medium_edge = {medium!r} should be below messages.high_edge = {high!r}")
    for name in ("data_checks.max_games_short", "data_checks.max_games_over", "health.late_games_allowed",
                 "pipeline.closing_minutes_before", "pipeline.early_start_minutes", "pipeline.lock_wait_minutes",
                 "pipeline.command_wait_minutes",
                 "messages.early_season_days", "messages.retry_hours"):
        value = settings.get_path(name)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            problems.append(f"{name} = {value!r} should be a whole number of at least 0")
    pause = settings.downloads.pause_seconds
    if isinstance(pause, bool) or not isinstance(pause, (int, float)) or pause < 0.5:
        problems.append(f"downloads.pause_seconds = {pause!r} should be at least 0.5, to stay polite to the sites")
    for name in ("sources.retrosheet_season_url", "sources.retrosheet_postseason_url", "sources.mlb_api_url",
                 "sources.chadwick_people_url", "sources.open_meteo_previous_runs_url", "sources.free_odds_2025_url",
                 "sources.odds_api_url"):
        url = settings.get_path(name)
        if not isinstance(url, str) or not url.startswith("https://"):
            problems.append(f"{name} should be a web address starting with https://")
    retro_url, people_url = settings.sources.retrosheet_season_url, settings.sources.chadwick_people_url
    if isinstance(retro_url, str) and "{season}" not in retro_url:
        problems.append("sources.retrosheet_season_url needs {season} where the year goes")
    if isinstance(people_url, str) and "{part}" not in people_url:
        problems.append("sources.chadwick_people_url needs {part} where the file's part (0-9 or a-f) goes")
    dome = settings.weather.dome_temperature_c
    if isinstance(dome, bool) or not isinstance(dome, (int, float)) or not 10 <= dome <= 35:
        problems.append(f"weather.dome_temperature_c = {dome!r} should be a room temperature in Celsius, like 22")
    books = settings.odds_api.history_bookmakers
    if not books or not all(isinstance(b, str) and b for b in books):
        problems.append("odds_api.history_bookmakers should be a list of bookmaker keys, like [\"pinnacle\"]")
    live_books = settings.odds_api.live_bookmakers
    if not live_books or not all(isinstance(b, str) and b for b in live_books):
        problems.append("odds_api.live_bookmakers should be a list of bookmaker keys, like [\"pinnacle\"]")
    live_markets = settings.odds_api.live_markets
    if not live_markets or not isinstance(live_markets, list) or not set(live_markets) <= {"h2h", "totals"}:
        problems.append("odds_api.live_markets should list h2h (moneyline), totals or both, like [\"h2h\", \"totals\"]")
    for name in ("pipeline.results_time", "pipeline.daily_time", "pipeline.update_from", "pipeline.update_to",
                 "pipeline.closing_from", "pipeline.closing_to"):
        try:
            datetime.strptime(settings.get_path(name), "%H:%M")
        except (TypeError, ValueError):
            problems.append(f"{name} should be a Manila time like \"15:00\"")
    seasons_wanted = settings.odds_api.history_seasons
    if not all(isinstance(s, int) and not isinstance(s, bool) for s in seasons_wanted):
        problems.append("odds_api.history_seasons should be a list of years, like [2021, 2022]")
    choice("project.mode", {"paper", "live"})
    choice("money.staking", {"fixed", "kelly"})
    choice("model.calibration", {"sigmoid", "isotonic", "none"})
    for name in ("model.lightgbm.learning_rate", "model.lightgbm.feature_fraction", "model.lightgbm.bagging_fraction"):
        share(name)
    grids = {
        "model.lightgbm.num_leaves": (int, 2), "model.lightgbm.rounds": (int, 1),
        "model.lightgbm.min_data_in_leaf": (int, 1), "model.lightgbm.lambda_l2": (float, 0),
        "model.logistic.penalties": (float, 0),
    }
    for name, (kind, low) in grids.items():
        values = settings.get_path(name)
        good = isinstance(values, list) and values and all(
            not isinstance(v, bool) and isinstance(v, (int, float) if kind is float else int) and v >= low
            for v in values)
        if not good:
            problems.append(f"{name} should be a list of numbers of at least {low}, like {settings.get_path(name)!r}")
    start = settings.paper_test.start_date
    if start != "":
        try:
            date.fromisoformat(start)
        except (TypeError, ValueError):
            problems.append(f"paper_test.start_date = {start!r} should be empty or a date like \"2027-03-25\"")
    if not problems:  # these compare values that passed the checks above
        money = settings.money
        if money.kelly_min_stake_share > money.kelly_max_stake_share:
            problems.append("money.kelly_min_stake_share is bigger than money.kelly_max_stake_share")
        if money.fixed_stake_share > money.max_daily_stake_share:
            problems.append("money.fixed_stake_share is bigger than the daily cap money.max_daily_stake_share")
        if money.parlay.min_legs < 2:
            problems.append("money.parlay.min_legs should be at least 2: a parlay joins two or more picks")
        if money.parlay.stake_share > money.max_daily_stake_share:
            problems.append("money.parlay.stake_share is bigger than the daily cap money.max_daily_stake_share")
        if settings.history.first_season > settings.history.last_season:
            problems.append("history.first_season is after history.last_season")
        if not 1 <= settings.features.late_season_month <= 12:
            problems.append("features.late_season_month should be a month number, 1 to 12")
        seasons = settings.success.dev_seasons
        if not seasons or not all(isinstance(s, int) for s in seasons):
            problems.append("success.dev_seasons should be a list of years, like [2019, 2021]")
        elif settings.success.min_seasons_won > len(seasons):
            problems.append("success.min_seasons_won is more than the number of success.dev_seasons")
        elif settings.model.first_train_season > min(seasons) - 2:
            problems.append("model.first_train_season leaves no seasons to train and tune on before the first of "
                            "success.dev_seasons: it should be at least 2 seasons earlier")
        elif settings.success.final_exam_season in seasons:
            problems.append("success.final_exam_season can't also be one of success.dev_seasons")
        if not problems:
            grid = settings.model.lightgbm
            size = len(grid.num_leaves) * len(grid.rounds) * len(grid.min_data_in_leaf) * len(grid.lambda_l2)
            if size > settings.model.max_tuning_settings:
                problems.append(f"the [model.lightgbm] grid has {size} settings, more than model.max_tuning_settings")
            if len(settings.model.logistic.penalties) > settings.model.max_tuning_settings:
                problems.append("model.logistic.penalties has more settings than model.max_tuning_settings")
    bug_check = settings.success.bug_check_profit
    if isinstance(bug_check, bool) or not isinstance(bug_check, (int, float)) or not -1 < bug_check < 0:
        problems.append(f"success.bug_check_profit = {bug_check!r} should be a negative share, like -0.15")
    try:
        datetime.strptime(settings.success.picks_deadline_manila, "%H:%M")
    except (TypeError, ValueError):
        problems.append("success.picks_deadline_manila should be a time like \"15:30\"")
    for name in ("time.display_timezone", "time.us_timezone"):
        try:
            ZoneInfo(settings.get_path(name))
        except (ZoneInfoNotFoundError, TypeError, ValueError):
            problems.append(f"{name} isn't a time zone name like \"Asia/Manila\" (on Windows, install tzdata)")
    if problems:
        raise ConfigError(f"{SETTINGS_FILE} has values that don't make sense:\n  - " + "\n  - ".join(problems))


# ---------------------------------------------------------------- secrets


@dataclass(frozen=True)
class SecretStatus:
    """Whether one secret is present, and where it came from. Never holds the value."""

    name: str  # like "telegram.bot_token"
    env_var: str  # like "PS5_TELEGRAM_BOT_TOKEN"
    present: bool
    source: str | None  # "config/secrets.toml", "environment variable" or None


class Secrets:
    """The keys and tokens. Use require('telegram.bot_token') to get one."""

    def __init__(
        self,
        values: dict[str, str],
        sources: dict[str, str],
        names: list[str],
        file_exists: bool,
        placeholders: set[str],
    ) -> None:
        self._values = values
        self._sources = sources
        self._names = names
        self._file_exists = file_exists
        self._placeholders = placeholders

    def __repr__(self) -> str:  # never shows a value
        present = sum(1 for name in self._names if name in self._values)
        return f"Secrets({present} of {len(self._names)} present)"

    __str__ = __repr__

    @property
    def names(self) -> list[str]:
        return list(self._names)

    def has(self, name: str) -> bool:
        return name in self._values

    def require(self, name: str) -> str:
        """Return a secret, or explain exactly where to put it if it's missing."""
        if name in self._values:
            return self._values[name]
        if name not in self._names:
            raise ConfigError(f"There's no secret '{name}' in {SECRETS_EXAMPLE_FILE}. Add it there first.")
        raise MissingSecretError(self._missing_message(name))

    def status(self) -> list[SecretStatus]:
        return [
            SecretStatus(name, env_var_name(name), name in self._values, self._sources.get(name))
            for name in self._names
        ]

    def missing_message(self, name: str) -> str:
        return self._missing_message(name)

    def redact(self, text: str) -> str:
        """Replace any secret found in text with ***, before the text is logged or saved."""
        for value in sorted(self._values.values(), key=len, reverse=True):
            if len(value) >= 6:  # a very short value would hide ordinary words
                text = text.replace(value, "***")
        return text

    def _missing_message(self, name: str) -> str:
        section, _, key = name.rpartition(".")
        where = f"under [{section}] as {key} = \"...\", or set the environment variable {env_var_name(name)}"
        if not self._file_exists:
            return (
                f"The secret {name} is missing: {SECRETS_FILE} doesn't exist yet. Copy {SECRETS_EXAMPLE_FILE} "
                f"to {SECRETS_FILE}, then put it there {where}. Never paste it into Claude."
            )
        if name in self._placeholders:
            return (
                f"The secret {name} still has its PASTE-... placeholder in {SECRETS_FILE}. "
                f"Put the real value there {where}. Never paste it into Claude."
            )
        return f"The secret {name} is missing. Put it in {SECRETS_FILE} {where}. Never paste it into Claude."


def load_secrets(root: Path | None = None, environ: Mapping[str, str] | None = None) -> Secrets:
    """Read config/secrets.toml (if it exists) and environment variables. Never prints a value."""
    root = Path(root) if root else PROJECT_ROOT
    env = os.environ if environ is None else environ
    example_path = root / SECRETS_EXAMPLE_FILE
    if not example_path.exists():
        raise ConfigError(f"{SECRETS_EXAMPLE_FILE} is missing. Run 'git checkout {SECRETS_EXAMPLE_FILE}'.")
    example = flatten(_read_toml(example_path, SECRETS_EXAMPLE_FILE, f"Run 'git checkout {SECRETS_EXAMPLE_FILE}'."))
    names = [".".join(path) for path in example]
    env_names = _env_names(example, "secrets")

    secrets_path = root / SECRETS_FILE
    file_exists = secrets_path.exists()
    from_file: dict[str, Any] = {}
    if file_exists:
        fix = 'Open it in VS Code and check that line: each value needs double quotes, like key = "abc".'
        from_file = {".".join(p): v for p, v in flatten(_read_toml(secrets_path, SECRETS_FILE, fix)).items()}

    values: dict[str, str] = {}
    sources: dict[str, str] = {}
    placeholders: set[str] = set()
    for env_name, path in env_names.items():
        name = ".".join(path)
        raw = env.get(env_name)
        source = "environment variable"
        if raw is None or not str(raw).strip():
            raw, source = from_file.get(name), SECRETS_FILE
        if raw is None:
            continue
        text = str(raw).strip()  # a chat ID typed without quotes arrives as a number
        if not text:
            continue
        if text.startswith(PLACEHOLDER_PREFIX) or text == str(example[path]):
            placeholders.add(name)
            continue
        values[name] = text
        sources[name] = source
    return Secrets(values, sources, names, file_exists, placeholders)


# ---------------------------------------------------------------- both


@dataclass(frozen=True)
class Config:
    """Everything a command needs to know: the project folder, settings and secrets."""

    root: Path
    settings: Settings
    secrets: Secrets

    def path(self, setting_value: str) -> Path:
        """Turn a path setting like 'data/mlb.db' into a full path inside the project."""
        path = Path(setting_value)
        return path if path.is_absolute() else self.root / path


def load_config(root: Path | None = None, environ: Mapping[str, str] | None = None) -> Config:
    """Load settings and secrets for the project in `root` (normally this repo)."""
    root = Path(root).resolve() if root else PROJECT_ROOT
    return Config(root, load_settings(root, environ), load_secrets(root, environ))


def unknown_env_vars(config: Config, environ: Mapping[str, str] | None = None) -> list[str]:
    """PS5_ environment variables that match no setting or secret, probably typos."""
    env = os.environ if environ is None else environ
    known = {env_var_name(name) for name in config.settings.flat()}
    known |= {env_var_name(name) for name in config.secrets.names}
    return sorted(name for name in env if name.startswith(ENV_PREFIX) and name not in known | TOOL_ENV_VARS)
