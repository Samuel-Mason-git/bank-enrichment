"""The Over Time page's sections: the heatmap and its % of income switch, the biggest movers, following categories,
and income by source."""
import json
from pathlib import Path

import streamlit as st
from streamlit.testing.v1 import AppTest

import database_functions
from tests.local_helpers import insert_transaction, label

DASHBOARD = str(Path(__file__).parent.parent / "src" / "dashboard" / "dashboard.py")

# Six past months: Eating Out doubles in the last three, Transport falls, two income sources.
SPEND = {"Eating Out": [100, 100, 100, 200, 200, 200], "Transport": [300, 300, 300, 240, 240, 240],
         "Groceries": [400, 400, 400, 400, 400, 400]}
MONTHS = ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06"]


def _seed(db):
    database_functions._seed_taxonomy()
    n = 0
    for i, month in enumerate(MONTHS):
        for sub, amounts in SPEND.items():
            n += 1
            insert_transaction(db, f"s{n}", amount=-amounts[i], merchant_name=sub, created_at=f"{month}-10 12:00:00")
            label(db, f"s{n}", "Food & Drink" if sub != "Transport" else "Transport", sub)
        for sub, amount in (("Salary", 2000), ("Property Income", 500)):
            n += 1
            insert_transaction(db, f"i{n}", amount=amount, counterparty_name=sub, created_at=f"{month}-25 12:00:00")
            label(db, f"i{n}", "Income", sub)


def _app():
    st.cache_data.clear()
    return AppTest.from_file(DASHBOARD, default_timeout=60).switch_page("views/over_time.py").run()


def _specs(at):
    return [json.loads(c.proto.spec) for c in at.get("plotly_chart")]


def _heatmap(at):
    return next(s for s in _specs(at) if s["data"][0]["type"] == "heatmap")["data"][0]


def test_the_heatmap_shows_pounds_then_share_of_income(db):
    _seed(db)
    at = _app()
    assert not at.exception
    heat = _heatmap(at)
    assert heat["y"][-1] == "Food & Drink" and heat["y"][0] == "Transport"   # biggest on top
    assert "£500" in heat["text"][-1]
    at.radio(key="over_time_heat_mode").set_value("% of income").run()
    assert not at.exception
    assert "20%" in _heatmap(at)["text"][-1]   # £500 of £2,500


def test_the_biggest_movers_name_what_changed(db):
    _seed(db)
    at = _app()
    text = " ".join(md.value for md in at.markdown)
    assert "Biggest movers" in text
    assert "▲ **Food & Drink**: £600.00 a month, up £100.00 (+20%)" in text
    assert "▼ **Transport**: £240.00 a month, down £60.00 (-20%)" in text


def test_following_one_category_shows_its_subcategories_and_several_are_compared_as_lines(db):
    _seed(db)
    at = _app()
    assert at.multiselect(key="over_time_track").value == ["Food & Drink", "Transport"]
    many = next(s for s in _specs(at) if {t.get("name") for t in s["data"]} == {"Food & Drink", "Transport"})
    assert all(t["type"] == "scatter" for t in many["data"])
    at.multiselect(key="over_time_track").set_value(["Food & Drink"]).run()
    assert not at.exception
    titles = " ".join(str(s["layout"].get("title", "")) for s in _specs(at))
    assert "Food & Drink each month" in titles
    subs = next(s for s in _specs(at) if any(a.get("text") == "Eating Out" for a in s["layout"].get("annotations", [])))
    assert {a["text"] for a in subs["layout"]["annotations"]} >= {"Eating Out", "Groceries"}


def test_income_is_split_by_source_and_the_typical_month_shows_the_trend(db):
    _seed(db)
    at = _app()
    text = " ".join(md.value for md in at.markdown)
    assert "Income by source" in text
    income = next(s for s in _specs(at) if {t.get("name") for t in s["data"]} == {"Salary", "Property Income"})
    assert income["layout"]["barmode"] == "stack"
    assert any("From 6 months: Jan 2026 to Jun 2026." == c.value for c in at.caption)
    spend_card = next(md.value for md in at.markdown if ">Spend</div>" in md.value and "background:" in md.value)
    assert "£820.00" in spend_card and "5.0%" in spend_card   # median month, and the last three up on the three before
