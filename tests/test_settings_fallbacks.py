"""When a setting can't be read, or holds a value out of range, it falls back to its default and says so in
the log. It mustn't look like the saved value."""
import logging

import app_settings
from app_settings import Setting

BUDGET_DAY = Setting("test_budget_day", 15, low=1, high=28)


def test_a_setting_that_isnt_saved_is_the_default_and_logs_nothing(monkeypatch, caplog):
    monkeypatch.setattr(app_settings, "get_setting", lambda key, default: default)
    with caplog.at_level(logging.DEBUG):
        assert app_settings.get(BUDGET_DAY) == 15
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


def test_a_database_error_falls_back_to_the_default_and_logs_an_error(monkeypatch, caplog):
    def broken(key, default):
        raise OSError("connection refused")
    monkeypatch.setattr(app_settings, "get_setting", broken)
    with caplog.at_level(logging.WARNING):
        assert app_settings.get(BUDGET_DAY) == 15
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert errors and "test_budget_day" in errors[0].getMessage() and "OSError" in errors[0].getMessage()


def test_a_stored_value_out_of_range_falls_back_and_logs_a_warning(monkeypatch, caplog):
    monkeypatch.setattr(app_settings, "get_setting", lambda key, default: 99)
    with caplog.at_level(logging.WARNING):
        assert app_settings.get(BUDGET_DAY) == 15
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings and "out of range" in warnings[0].getMessage()


def test_a_valid_stored_value_is_used_and_logs_nothing(monkeypatch, caplog):
    monkeypatch.setattr(app_settings, "get_setting", lambda key, default: 20)
    with caplog.at_level(logging.WARNING):
        assert app_settings.get(BUDGET_DAY) == 20
    assert not caplog.records
