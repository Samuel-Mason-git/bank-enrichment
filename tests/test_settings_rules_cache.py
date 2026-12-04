"""The Rules and Settings pages read their settings, rules, subcategories and budget standing once a minute,
not on every rerun, and the Rules page loads only the payload fields a rule can match on. The matching must
not change: the same rules match the same payments whether a payment is read in full or narrowed."""
from pathlib import Path

import pytest
import streamlit as st
import alert_settings as AS
import checks_settings as CS
import app_settings
import budgets
import database_functions
import rule_store
import transaction_reads
from check_rules import payload_field
from dashboard_helpers import RULE_FIELDS, first_rule_for, rule_matches
from settings_tabs.shared import read_setting
from streamlit.testing.v1 import AppTest

from tests.local_helpers import write_to_db

_DASHBOARD_PATH = str(Path(__file__).parent.parent / "src" / "dashboard" / "dashboard.py")


def _app(page: str) -> AppTest:
    at = AppTest.from_file(_DASHBOARD_PATH, default_timeout=30)
    at.switch_page(f"views/{page}.py")
    return at.run()


@pytest.fixture(autouse=True)
def _clear_streamlit_cache():
    """The page reads are cached process-wide, so an earlier test's reads must not warm this test's first run."""
    st.cache_data.clear()
    st.cache_resource.clear()
    yield
    st.cache_data.clear()


class _Counter:
    """Wraps a function and counts its calls."""

    def __init__(self, fn):
        self.fn = fn
        self.calls = 0

    def __call__(self, *args, **kwargs):
        self.calls += 1
        return self.fn(*args, **kwargs)


def _payment(id, data):
    """A transaction as it arrives: a Monzo webhook whose payload's data is `data` (or absent, when None)."""
    payload = {"type": "transaction.created"}
    if data is not None:
        payload["data"] = data
    return {"id": id, "payload": payload}


# Payloads of every shape a rule can meet: full, sparse, a merchant that is not an object, and no data at all.
PAYMENTS = [
    _payment("tx_full", {
        "amount": -1234, "currency": "GBP", "description": "TESCO STORES 4321", "category": "groceries",
        "merchant": {"name": "Tesco", "id": "merch_1", "logo": "https://example.test/logo.png"},
        "counterparty": {"name": "Bob", "account_number": "12345678"},
        "scheme": "uk_retail_pot", "notes": "weekly shop", "created": "2026-01-15T10:00:00Z",
    }),
    _payment("tx_sparse", {"amount": 500, "currency": "GBP", "merchant": None, "counterparty": {}}),
    _payment("tx_odd_merchant", {"amount": -2000, "merchant": "Shop", "category": None,
                                 "description": "Shop card 99", "scheme": "mastercard"}),
    _payment("tx_no_data", None),
]


def _rule(field, match_type, value, field_2=None, match_type_2=None, value_2=None):
    return {"id": 1, "name": "r", "enabled": True,
            "match_field": field, "match_type": match_type, "match_value": value,
            "match_field_2": field_2, "match_type_2": match_type_2, "match_value_2": value_2}


RULES = [
    _rule("merchant_name", "contains", "tesco"),
    _rule("merchant_name", "exact", "shop"),
    _rule("counterparty_name", "regex", "^b"),
    _rule("description", "contains", "stores"),
    _rule("category", "exact", "groceries"),
    _rule("scheme", "exact", "uk_retail_pot"),
    _rule("amount", "amount_range", "5-20"),
    _rule("amount", "amount_exact", "12.34"),
    _rule("amount", "amount_negative", "any"),
    _rule("amount", "amount_positive", "any"),
    _rule("merchant_name", "contains", "tesco", "amount", "amount_negative", "any"),
    _rule("description", "regex", "stor", "counterparty_name", "exact", "bob"),
    _rule("merchant_name", "contains", "nothing matches this"),
]


def test_rule_test_payments_keep_every_field_a_rule_matches_on(db):
    """The narrowed payload gives every rule field the same value as the full payload, so every rule matches the
    same payments as before, and only the matcher's fields are loaded."""
    write_to_db(db, PAYMENTS)
    full = {r[0]: r[1] for r in db.execute("SELECT id, raw_payload->'data' FROM transactions").fetchall()}
    narrowed = rule_store.get_rule_test_transactions()
    assert len(narrowed) == len(PAYMENTS)

    allowed = {"merchant", "counterparty", "amount", "description", "category", "scheme"}
    for row in narrowed:
        assert set((row["data"] or {}).keys()) <= allowed, "the query loads fields no rule matches on"
        before, after = full[row["id"]], row["data"]
        for field in RULE_FIELDS:
            assert payload_field(after or {}, field) == payload_field(before or {}, field), (row["id"], field)

    matches = 0
    for rule in RULES:
        for row in narrowed:
            now = rule_matches(rule, row["data"])
            assert now == rule_matches(rule, full[row["id"]]), (rule["match_field"], rule["match_type"], row["id"])
            matches += now
    assert matches >= 5, "the rules should match some payments, or the comparison proves nothing"

    for row in narrowed:
        assert first_rule_for(RULES, row["data"]) == first_rule_for(RULES, full[row["id"]])


def test_rules_page_reads_rules_and_subcategories_once_a_minute(db, monkeypatch):
    write_to_db(db, PAYMENTS[:1])
    rule_id = rule_store.add_rule({"name": "Tesco", "match_field": "merchant_name", "match_type": "contains",
                                   "match_value": "tesco", "auto_context": "Groceries", "auto_skip": False,
                                   "subcategory_id": None})
    rule_reads = _Counter(rule_store._rows)
    subcategory_reads = _Counter(transaction_reads._rows)
    monkeypatch.setattr(rule_store, "_rows", rule_reads)
    monkeypatch.setattr(transaction_reads, "_rows", subcategory_reads)

    at = _app("rules")
    assert not at.exception
    assert rule_reads.calls + subcategory_reads.calls > 0

    rule_reads.calls = subcategory_reads.calls = 0
    at.run()
    assert not at.exception
    assert rule_reads.calls + subcategory_reads.calls == 0, "a second Rules rerun read the database again"

    at.button(key=f"rule_toggle_{rule_id}").click().run()
    assert not at.exception
    assert rule_reads.calls > 0, "a saved change must be read again, not served from the cache"
    assert rule_store.get_rules()[0]["enabled"] is False


def test_settings_reruns_do_not_reread_settings_budgets_or_categories(db, monkeypatch):
    database_functions._seed_taxonomy()
    counters = {
        "settings": _Counter(app_settings.get_setting),
        "budget spend": _Counter(budgets.spend_by_month),
        "categories": _Counter(transaction_reads._rows),
    }
    monkeypatch.setattr(app_settings, "get_setting", counters["settings"])
    monkeypatch.setattr(budgets, "spend_by_month", counters["budget spend"])
    monkeypatch.setattr(transaction_reads, "_rows", counters["categories"])

    at = _app("settings")
    assert not at.exception
    assert sum(c.calls for c in counters.values()) > 0

    for c in counters.values():
        c.calls = 0
    at.run()
    assert not at.exception
    assert {name: c.calls for name, c in counters.items()} == {"settings": 0, "budget spend": 0, "categories": 0}


def test_a_saved_setting_is_read_fresh_after_the_save(db):
    before = bool(read_setting(AS.UNUSUAL_ON))
    at = _app("settings")
    at.toggle(key="unusual_on").set_value(not before).run()
    at.button(key="alerts_save").click().run()
    assert not at.exception
    assert bool(read_setting(AS.UNUSUAL_ON)) is (not before)


def test_hiding_the_overview_line_is_seen_by_the_checks_settings_read(db):
    """Hiding the Overview problem line writes the setting off. Settings > Checks reads it from a cache, so the
    hide has to clear that cache: otherwise a later Checks save would write it back on."""
    db.execute("INSERT INTO runs (started_at, status) VALUES (now(), 'problems')")
    app_settings.save(CS.OVERVIEW_LINE_ON, True)
    st.cache_data.clear()
    assert read_setting(CS.OVERVIEW_LINE_ON) is True  # now cached, as Settings > Checks would have it

    at = _app("overview")
    assert not at.exception
    at.button(key="hide_problem_line").click().run()
    assert not at.exception
    assert read_setting(CS.OVERVIEW_LINE_ON) is False
    assert app_settings.get(CS.OVERVIEW_LINE_ON) is False
