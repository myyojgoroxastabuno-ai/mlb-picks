"""Tests for src/config.py: settings, secrets and environment overrides."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from src.config import (
    ConfigError,
    MissingSecretError,
    UnknownSettingError,
    env_var_name,
    load_config,
    load_secrets,
    load_settings,
    unknown_env_vars,
)


def test_real_settings_file_loads_with_every_money_rule(config):
    money = config.settings.money
    assert money.min_edge == 0.03
    assert money.max_picks_per_day == 3
    assert money.max_daily_stake_share == 0.06
    assert money.fixed_stake_share == 0.01
    assert money.reference_odds_worse_by == 0.03
    assert money.lean_min_gap == 0.01
    assert money.price_checks_per_day == 3
    assert money.stops.max_drawdown == 0.25
    assert money.stops.max_losing_streak == 5
    assert money.kelly_fraction == 0.25
    assert (money.kelly_min_stake_share, money.kelly_max_stake_share) == (0.01, 0.03)
    assert money.parlay.enabled is True  # the parlay is part of version 1
    assert (money.parlay.max_per_day, money.parlay.min_legs, money.parlay.stake_share) == (1, 2, 0.01)
    assert config.settings.paper_test.weeks == 8
    assert config.settings.project.mode == "paper"


def test_success_criteria_are_settings(config):
    success = config.settings.success
    assert success.dev_seasons == [2019, 2021, 2022, 2023, 2024, 2025]
    assert success.final_exam_season == 2026
    assert success.min_seasons_won == 4
    assert success.confidence_level == 0.95
    assert success.min_logged_prices == 100
    assert success.max_calibration_gap == 0.03
    assert success.min_on_time_share == 0.95
    assert success.min_closing_price_share == 0.90
    assert success.incident_free_days == 14
    assert success.bug_check_profit == -0.15
    assert success.live_clv_window_bets == 200
    assert success.picks_deadline_manila == "15:30"


def test_every_setting_has_a_one_line_comment():
    for number, line in enumerate((Path(__file__).parent.parent / "config/settings.toml").read_text().splitlines(), 1):
        if "=" in line and not line.lstrip().startswith("#"):
            assert "#" in line, f"settings.toml line {number} needs a one-line comment: {line}"


def test_unknown_setting_gives_a_clear_error(config):
    with pytest.raises(UnknownSettingError, match=re.escape("no setting 'money.min_edgee'")):
        _ = config.settings.money.min_edgee
    assert not hasattr(config.settings.money, "min_edgee")  # still behaves like a normal missing attribute


def test_settings_cannot_be_changed_through_a_list(config):
    config.settings.success.dev_seasons.append(2026)
    assert 2026 not in config.settings.success.dev_seasons


def test_environment_variable_overrides_a_setting(project):
    settings = load_settings(project, environ={"PS5_MONEY_MIN_EDGE": "0.04", "PS5_MONEY_MAX_PICKS_PER_DAY": "2"})
    assert settings.money.min_edge == 0.04
    assert settings.money.max_picks_per_day == 2  # converted to a whole number, like the original


def test_environment_overrides_keep_types_for_bools_lists_and_nested_sections(project):
    settings = load_settings(project, environ={
        "PS5_MONEY_PARLAY_ENABLED": "no",
        "PS5_MONEY_STOPS_MAX_DRAWDOWN": "0.2",
        "PS5_SUCCESS_DEV_SEASONS": "[2021, 2022, 2023, 2024]",
    })
    assert settings.money.parlay.enabled is False
    assert settings.money.stops.max_drawdown == 0.2
    assert settings.success.dev_seasons == [2021, 2022, 2023, 2024]


def test_a_badly_typed_override_names_the_variable(project):
    with pytest.raises(ConfigError, match=re.escape("PS5_MONEY_MAX_PICKS_PER_DAY='three' should be a whole number")):
        load_settings(project, environ={"PS5_MONEY_MAX_PICKS_PER_DAY": "three"})


def test_env_var_names_follow_one_rule():
    assert env_var_name("money.min_edge") == "PS5_MONEY_MIN_EDGE"
    assert env_var_name(("money", "stops", "max_drawdown")) == "PS5_MONEY_STOPS_MAX_DRAWDOWN"
    assert env_var_name("telegram.bot_token") == "PS5_TELEGRAM_BOT_TOKEN"


def test_misspelled_environment_variable_is_reported(config):
    env = {"PS5_MONEY_MIN_EGDE": "0.04", "PS5_MONEY_MIN_EDGE": "0.04", "PS5_NO_VENV_SWITCH": "1", "PATH": "x"}
    assert unknown_env_vars(config, env) == ["PS5_MONEY_MIN_EGDE"]


@pytest.mark.parametrize(
    ("variable", "value", "complaint"),
    [
        ("PS5_MONEY_MIN_EDGE", "3", "money.min_edge = 3"),  # 3 instead of 0.03
        ("PS5_MONEY_MAX_DAILY_STAKE_SHARE", "6.0", "money.max_daily_stake_share"),
        ("PS5_MONEY_MAX_PICKS_PER_DAY", "0", "money.max_picks_per_day = 0"),
        ("PS5_MONEY_STAKING", "all-in", "money.staking"),
        ("PS5_PROJECT_MODE", "real", "project.mode"),
        ("PS5_MONEY_KELLY_MIN_STAKE_SHARE", "0.05", "kelly_min_stake_share is bigger"),
        ("PS5_SUCCESS_BUG_CHECK_PROFIT", "0.15", "should be a negative share"),
        ("PS5_SUCCESS_PICKS_DEADLINE_MANILA", "3:30 PM", "picks_deadline_manila"),
        ("PS5_TIME_DISPLAY_TIMEZONE", "Manila", "time.display_timezone"),
        ("PS5_SUCCESS_MIN_SEASONS_WON", "7", "more than the number of success.dev_seasons"),
        ("PS5_MONEY_PARLAY_MIN_LEGS", "1", "money.parlay.min_legs should be at least 2"),
        ("PS5_MONEY_PARLAY_STAKE_SHARE", "0.1", "money.parlay.stake_share is bigger than the daily cap"),
        ("PS5_DOWNLOADS_PAUSE_SECONDS", "0.1", "should be at least 0.5, to stay polite"),
        ("PS5_SOURCES_MLB_API_URL", "http://statsapi.mlb.com/api/v1", "sources.mlb_api_url should be a web address"),
        ("PS5_SOURCES_RETROSHEET_SEASON_URL", "https://example.org/2021.zip", "needs {season}"),
        ("PS5_SOURCES_CHADWICK_PEOPLE_URL", "https://example.org/people.csv", "needs {part}"),
        ("PS5_HISTORY_FIRST_SEASON", "2030", "history.first_season is after history.last_season"),
        ("PS5_DATA_CHECKS_MAX_GAMES_SHORT", "-1", "data_checks.max_games_short = -1"),
        ("PS5_WEATHER_DOME_TEMPERATURE_C", "72", "should be a room temperature in Celsius"),  # Fahrenheit by mistake
        ("PS5_ODDS_API_HISTORY_BOOKMAKERS", "[]", "odds_api.history_bookmakers should be a list"),
        ("PS5_ODDS_API_HISTORY_CREDIT_LIMIT", "0", "odds_api.history_credit_limit = 0"),
        ("PS5_SOURCES_ODDS_API_URL", "http://api.the-odds-api.com/v4", "sources.odds_api_url should be a web"),
        ("PS5_FEATURES_RUN_DIFF_GAMES", "[]", "features.run_diff_games should be a list"),
        ("PS5_FEATURES_ELO_SEASON_CARRY", "1.5", "features.elo.season_carry = 1.5"),
        ("PS5_FEATURES_SHRINK_STARTER_BF", "-5", "features.shrink.starter_bf = -5"),
        ("PS5_FEATURES_LATE_SEASON_MONTH", "13", "features.late_season_month should be a month number"),
        ("PS5_MODEL_CALIBRATION", "platt", "model.calibration"),
        ("PS5_MODEL_FIRST_TRAIN_SEASON", "2018", "leaves no seasons to train and tune on"),
        ("PS5_MODEL_LIGHTGBM_NUM_LEAVES", "[1, 15]", "model.lightgbm.num_leaves should be a list"),
        ("PS5_MODEL_LIGHTGBM_ROUNDS", "[100, 200, 300, 400, 500, 600]", "the [model.lightgbm] grid has 48 settings"),
        ("PS5_MODEL_LOGISTIC_PENALTIES", "[-1, 1]", "model.logistic.penalties should be a list"),
        ("PS5_MODEL_LIGHTGBM_FEATURE_FRACTION", "1.5", "model.lightgbm.feature_fraction = 1.5"),
        ("PS5_PAPER_TEST_START_DATE", "next Monday", "paper_test.start_date = 'next Monday'"),
        ("PS5_SUCCESS_FINAL_EXAM_SEASON", "2025", "can't also be one of success.dev_seasons"),
    ],
)
def test_settings_that_break_the_money_rules_are_refused(project, variable, value, complaint):
    with pytest.raises(ConfigError) as caught:
        load_settings(project, environ={variable: value})
    assert complaint in str(caught.value)


def test_typo_in_settings_file_gives_the_line(project):
    (project / "config/settings.toml").write_text("[money]\nmin_edge = = 0.03\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=r"config/settings.toml has a typo: .*line 2"):
        load_settings(project, environ={})


def test_missing_settings_file_says_how_to_get_it_back(project):
    (project / "config/settings.toml").unlink()
    with pytest.raises(ConfigError, match=re.escape("git checkout config/settings.toml")):
        load_settings(project, environ={})


def test_secrets_load_from_the_file(config):
    assert config.secrets.require("telegram.bot_token") == "123456789:FAKE-TOKEN-FOR-TESTS"
    assert config.secrets.require("telegram.chat_id") == "987654321"
    assert all(status.source == "config/secrets.toml" for status in config.secrets.status())


def test_missing_secrets_file_gives_the_friendly_error(project):
    (project / "config/secrets.toml").unlink()
    secrets = load_secrets(project, environ={})
    with pytest.raises(MissingSecretError) as caught:
        secrets.require("telegram.bot_token")
    message = str(caught.value)
    assert "The secret telegram.bot_token is missing: config/secrets.toml doesn't exist yet" in message
    assert "Copy config/secrets.example.toml" in message
    assert "[telegram] as bot_token" in message
    assert "PS5_TELEGRAM_BOT_TOKEN" in message


def test_missing_secret_names_it_and_where_it_goes(project):
    (project / "config/secrets.toml").write_text('[telegram]\nbot_token = "123:abc-real-looking"\n', encoding="utf-8")
    secrets = load_secrets(project, environ={})
    expected = "The secret odds_api.key is missing. Put it in config/secrets.toml under [odds_api] as key"
    with pytest.raises(MissingSecretError, match=re.escape(expected)):
        secrets.require("odds_api.key")


def test_placeholder_from_the_example_counts_as_missing(project):
    example = (project / "config/secrets.example.toml").read_text(encoding="utf-8")
    (project / "config/secrets.toml").write_text(example, encoding="utf-8")
    secrets = load_secrets(project, environ={})
    assert not secrets.has("telegram.bot_token")
    with pytest.raises(MissingSecretError, match=re.escape("still has its PASTE-... placeholder")):
        secrets.require("telegram.bot_token")


def test_environment_variable_overrides_a_secret(project):
    secrets = load_secrets(project, environ={"PS5_TELEGRAM_BOT_TOKEN": "555:from-the-cloud"})
    assert secrets.require("telegram.bot_token") == "555:from-the-cloud"
    sources = {s.name: s.source for s in secrets.status()}
    assert sources["telegram.bot_token"] == "environment variable"
    assert sources["telegram.chat_id"] == "config/secrets.toml"


def test_secrets_work_from_environment_alone(project):
    (project / "config/secrets.toml").unlink()
    env = {"PS5_TELEGRAM_BOT_TOKEN": "555:abcdef", "PS5_TELEGRAM_CHAT_ID": "42", "PS5_ODDS_API_KEY": "k" * 32}
    assert all(s.present for s in load_secrets(project, environ=env).status())


def test_chat_id_typed_without_quotes_still_works(project):
    (project / "config/secrets.toml").write_text("[telegram]\nchat_id = 987654321\n", encoding="utf-8")
    assert load_secrets(project, environ={}).require("telegram.chat_id") == "987654321"


def test_secret_values_never_show_in_printouts(config):
    shown = repr(config.secrets) + str(config.secrets) + repr(config.secrets.status()) + repr(config)
    assert "FAKE-TOKEN" not in shown
    assert "fake-odds-api-key" not in shown
    assert "3 of 3 present" in repr(config.secrets)


def test_redact_hides_secret_values(config):
    text = "GET https://api.telegram.org/bot123456789:FAKE-TOKEN-FOR-TESTS/sendMessage?key=fake-odds-api-key-for-tests"
    cleaned = config.secrets.redact(text)
    assert "FAKE-TOKEN" not in cleaned and "fake-odds-api-key" not in cleaned
    assert cleaned.count("***") == 2


def test_typo_in_secrets_file_never_shows_its_contents(project):
    (project / "config/secrets.toml").write_text('[telegram]\nbot_token = 123456:SECRET-VALUE\n', encoding="utf-8")
    with pytest.raises(ConfigError) as caught:
        load_secrets(project, environ={})
    assert "config/secrets.toml has a typo" in str(caught.value)
    assert "SECRET-VALUE" not in str(caught.value)


def test_notepad_byte_order_mark_is_fine(project):
    (project / "config/secrets.toml").write_bytes(b"\xef\xbb\xbf" + b'[telegram]\nbot_token = "123:abcdef"\n')
    assert load_secrets(project, environ={}).require("telegram.bot_token") == "123:abcdef"


def test_utf16_file_gets_a_clear_fix(project):
    (project / "config/secrets.toml").write_bytes('[telegram]\nbot_token = "1"\n'.encode("utf-16"))
    with pytest.raises(ConfigError, match="saved as UTF-16"):
        load_secrets(project, environ={})


def test_paths_are_inside_the_project(config):
    assert config.path(config.settings.paths.live_db) == config.root / "data" / "live.db"
    assert load_config(config.root, environ={}).root == config.root


def test_the_blend_weights_and_new_money_settings_are_checked(project) -> None:
    from src.config import ConfigError, load_config

    with pytest.raises(ConfigError, match="PS5_BLEND_MODEL_WEIGHT"):
        load_config(project, environ={"PS5_BLEND_MODEL_WEIGHT": "lots"})
    with pytest.raises(ConfigError, match=r"blend\.model_weight"):
        load_config(project, environ={"PS5_BLEND_MODEL_WEIGHT": "1000"})
    with pytest.raises(ConfigError, match=r"blend\.min_games"):
        load_config(project, environ={"PS5_BLEND_MIN_GAMES": "0"})
    with pytest.raises(ConfigError, match=r"money\.min_bet_php"):
        load_config(project, environ={"PS5_MONEY_MIN_BET_PHP": "-5"})
    settings = load_config(project, environ={"PS5_BLEND_MODEL_WEIGHT": "0.25"}).settings
    assert settings.blend.model_weight == 0.25
    with pytest.raises(ConfigError, match="PS5_BLEND_HOME_BONUS='maybe' should be true or false"):
        load_config(project, environ={"PS5_BLEND_HOME_BONUS": "maybe"})
    path = project / "config" / "settings.toml"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("home_bonus = true", 'home_bonus = "no"'), encoding="utf-8")
    with pytest.raises(ConfigError, match=r"blend\.home_bonus should be true or false"):
        load_config(project, environ={})


def test_the_message_settings_are_checked(project):
    with pytest.raises(ConfigError, match=r"messages\.medium_edge = 0\.09 should be below messages\.high_edge"):
        load_config(project, environ={"PS5_MESSAGES_MEDIUM_EDGE": "0.09"})
    with pytest.raises(ConfigError, match=r"messages\.retry_hours"):
        load_config(project, environ={"PS5_MESSAGES_RETRY_HOURS": "-1"})
    with pytest.raises(ConfigError, match=r"messages\.early_season_days"):
        load_config(project, environ={"PS5_MESSAGES_EARLY_SEASON_DAYS": "-3"})
    settings = load_config(project, environ={}).settings
    assert (settings.messages.medium_edge, settings.messages.high_edge, settings.messages.retry_hours) == (
        0.05, 0.08, 12)
