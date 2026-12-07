import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
import streamlit as st
import backups
import rule_store
import subscriptions
import taxonomy_edit
import payment_store
import subcategory_profiles
import transaction_reads
import database_functions
from streamlit.testing.v1 import AppTest

from tests.local_helpers import ensure_category, insert_transaction, write_to_db as _write_to_db

_DASHBOARD_PATH = str(
    Path(__file__).parent.parent / "src" / "dashboard" / "dashboard.py"
)


def _app(page: str = "overview") -> AppTest:
    """The dashboard, run once, open on one page (a file in src/dashboard/views).
    Only the open page runs, so a test reads that page's elements (and the
    sidebar's) straight off the AppTest."""
    at = AppTest.from_file(_DASHBOARD_PATH, default_timeout=30)
    if page != "overview":
        at.switch_page(f"views/{page}.py")
    return at.run()


def write_to_db(rows):
    """Transactions arriving and being answered, in the old write_to_db's shape."""
    _write_to_db(database_functions.get_con(), rows)


def update_classification(txn_id, category, subcategory, confidence, model):
    """Label a transaction, creating the category first if the default
    taxonomy doesn't have it."""
    ensure_category(database_functions.get_con(), category, subcategory)
    payment_store.update_classification(txn_id, category, subcategory, confidence, model)


def _has_card(overview_tab, label: str, value: str) -> bool:
    """Overview's Standard/Actual metric cards are custom HTML (st.markdown),
    not a real dataframe/metric widget -- each card's label and value live in
    the same markdown element's rendered HTML, so matching both substrings
    together identifies one specific card (Standard vs Actual for the same
    label always differ in value, since that's the whole point of the row)."""
    return any(label in md.value and value in md.value for md in overview_tab.markdown)


@pytest.fixture(autouse=True)
def _clear_streamlit_cache():
    """load_transactions()/load_taxonomy() are @st.cache_data-decorated with no
    arguments, and that cache is process-global -- not scoped per AppTest
    instance. Without clearing it, one test's seeded DB contents can silently
    leak into the next test's AppTest run since the cache key never changes."""
    st.cache_data.clear()
    st.cache_resource.clear()
    yield


def _seed(db):
    database_functions._seed_taxonomy()
    write_to_db([{
        "id": "tx_001",
        "payload": {"data": {
            "amount": -999, "currency": "GBP", "description": "Weekly shop",
            "category": "groceries", "merchant": {"name": "Tesco"},
            "counterparty": {"name": ""}, "is_load": False,
            "created": "2026-01-15T10:00:00Z", "settled": "2026-01-15T10:00:00Z",
        }},
        "user_context": "weekly shop", "skipped": False,
        "received_at": "2026-01-15T10:00:00", "enriched_at": "2026-01-15T10:00:01",
    }])


def test_dashboard_loads_without_error(db):
    _seed(db)
    at = _app()
    assert not at.exception


def test_search_with_regex_special_characters_does_not_crash(db):
    """Regression test for the ArrowInvalid crash: typing a search term with an
    unbalanced parenthesis used to bring down the whole dashboard."""
    _seed(db)
    at = _app()
    at.sidebar.text_input[0].set_value("Tesco (UK").run()
    assert not at.exception


def test_subscription_delete_requires_confirmation(db):
    """Clicking the subscription delete button must not delete immediately —
    it should show a confirm/cancel step first."""
    _seed(db)
    subscriptions.upsert_subscription("Netflix", 9.99, "monthly", "Netflix")

    at = _app("subscriptions")
    subs_tab = at
    delete_button = next(b for b in subs_tab.button if b.label == "✕")
    delete_button.click().run()

    assert not at.exception
    assert subscriptions.get_subscriptions(), "subscription should not be deleted yet"
    assert any("Delete" in w.value for w in at.warning)


def test_auto_switched_off_subscription_is_named_in_a_notice(db):
    """A subscription with no matching payment in two months is switched off on
    the first load of a session. The page must say which one, and why, so the
    lower Est. Monthly Cost is not a silent change."""
    _seed(db)
    subscriptions.upsert_subscription("Netflix", 9.99, "monthly", "Netflix")

    at = _app("subscriptions")
    assert not at.exception
    assert [s["active"] for s in subscriptions.get_subscriptions()] == [False]
    notices = [i.value for i in at.info]
    assert any("Netflix" in n and "no matching payment" in n for n in notices), notices


def test_subscriptions_tooltip_says_inactive_are_excluded(db):
    """The Est. Monthly Cost definition must say inactive subscriptions are left out."""
    _seed(db)
    subscriptions.upsert_subscription("Netflix", 9.99, "monthly", "Netflix")
    definition = ("Sum of every active subscription's amount, normalized to a monthly rate. "
                  "Inactive subscriptions are excluded.")

    at = _app("subscriptions")
    assert not at.exception
    bodies = [md.value for md in at.markdown if md.value.strip() == definition]
    assert len(bodies) == 1


def test_savings_rate_shows_dash_when_no_income(db):
    """Regression test: with only spend and zero income in range, Net %
    used to show a misleading '0.0%' (implying break-even) instead of '—'
    (undefined) — inconsistent with how the rest of the app handles undefined
    ratios (e.g. Category Drill-Down's 'Avg Spend' already used '—')."""
    _seed(db)  # spend-only seed data, no income transaction
    at = _app()
    overview_tab = at
    assert _has_card(overview_tab, "Net %", "—")


def test_card_definitions_open_in_a_popover_not_a_hover_title(db):
    """Regression test: a card's definition was only in a hover title, so a phone
    or touch screen could not read it. The card now has no title or ⓘ of its own,
    and its definition sits in a st.popover under it, opened by tapping ⓘ.
    Checked on one card per page that passes a definition: Overview, Over Time
    and Drill-Down."""
    _seed(db)
    update_classification("tx_001", "Food & Drink", "Groceries", 1.0, "test")

    def _card_markdowns(at, label: str) -> list[str]:
        """The markdown elements that draw this label's cards (its label is the uppercase caption in a card's div).
        Overview has two Income cards (Standard and Actual), so this is a list."""
        cards = [md.value for md in at.markdown if f">{label}</div>" in md.value and "background:" in md.value]
        assert cards, f"expected a {label!r} card"
        return cards

    cases = [
        ("overview", "All money in", "Every payment with a positive amount, whatever its category or role. "
                                     "Savings, investments and transfers coming in are in it too."),
        ("over_time", "Avg Income", "Average monthly income across the selected range."),
        ("drill_down", "Transactions", "Transactions in this category, in the selected range."),
    ]
    for page, label, definition in cases:
        at = _app(page)
        assert not at.exception
        for card in _card_markdowns(at, label):
            assert "title=" not in card, page
            assert "ⓘ" not in card, page
            assert definition not in card, page
        # The definition is in the popover's body, once on the page.
        bodies = [md.value for md in at.markdown if md.value.strip() == definition]
        assert len(bodies) == 1, (page, label)


def test_subscription_can_be_edited(db):
    """Regression test: subscriptions previously had no update path at all —
    upsert_subscription() is insert-only, so the only way to change a price
    was delete-and-recreate. Editing must update the existing row in place."""
    _seed(db)
    subscriptions.upsert_subscription("Netflix", 9.99, "monthly", "Netflix")

    at = _app("subscriptions")
    subs_tab = at
    edit_button = next(b for b in subs_tab.button if b.label == "✏️")
    edit_button.click().run()

    # number_input[0] is the "Add Subscription" form's amount field (always
    # rendered); the edit form's amount field is the second one on the page.
    # The new amount and the Save click go in one run, as a browser sends
    # them: a value typed into a form only counts once the form is submitted,
    # so a run in between (which newer Streamlit honours) would drop it.
    at.number_input[1].set_value(12.99)
    save_button = next(b for b in at.button if b.label == "Save")
    save_button.click().run()

    assert not at.exception
    subs = subscriptions.get_subscriptions()
    assert len(subs) == 1, "editing must not create a duplicate row"
    assert float(subs[0]["amount"]) == pytest.approx(12.99)
    assert subs[0]["name"] == "Netflix"


def test_settings_tab_shows_default_category_roles(db):
    _seed(db)  # seeds the full default taxonomy
    at = _app("settings")
    settings_tab = at

    parents = {p["name"]: p for p in transaction_reads.get_parents()}
    role_selectboxes = {sb.key: sb.value for sb in settings_tab.selectbox if sb.key.startswith("role_") and not sb.key.startswith("role_sub_")}
    assert role_selectboxes[f"role_{parents['Income']['id']}"] == "income"
    assert role_selectboxes[f"role_{parents['Investments']['id']}"] == "investment"
    assert role_selectboxes[f"role_{parents['Transfers']['id']}"] == "transfer"
    assert role_selectboxes[f"role_{parents['Bills & Utilities']['id']}"] == "spend"


def test_settings_tab_role_edit_persists(db):
    """Regression test for a real ordering bug found while writing an earlier
    version of this test (a data_editor grid, since replaced by a selectbox
    per category): get_parents() previously ordered only by transaction_count
    DESC with no tiebreaker, so rows with equal counts (the common case)
    could return in an unstable order across reruns."""
    _seed(db)
    at = _app("settings")
    settings_tab = at

    parents_before = {p["name"]: p for p in transaction_reads.get_parents()}
    bills_id = parents_before["Bills & Utilities"]["id"]
    role_select = next(sb for sb in settings_tab.selectbox if sb.key == f"role_{bills_id}")
    role_select.set_value("excluded").run()

    assert not at.exception
    parents = {p["name"]: p for p in transaction_reads.get_parents()}
    assert parents["Bills & Utilities"]["role"] == "excluded"
    assert parents["Income"]["role"] == "income", "unrelated categories must not be affected"


def test_settings_tab_subcategory_override_persists(db):
    _seed(db)
    at = _app("settings")
    settings_tab = at

    subs_before = {s["name"]: s for s in transaction_reads.get_subcategories() if s["parent_name"] == "Income"}
    refunds_id = subs_before["Refunds"]["id"]
    assert subs_before["Refunds"]["role_override"] == "excluded", "Refunds should default to excluded"

    override_select = next(sb for sb in settings_tab.selectbox if sb.key == f"role_sub_{refunds_id}")
    override_select.set_value("income").run()

    assert not at.exception
    subs_after = {s["name"]: s for s in transaction_reads.get_subcategories() if s["parent_name"] == "Income"}
    assert subs_after["Refunds"]["role_override"] == "income"


def test_settings_rename_subcategory_to_existing_name_shows_error_not_crash(db):
    """Regression test: subcategories has a UNIQUE(name, parent_id) constraint
    -- renaming one to a name already used by another subcategory under the
    same parent used to crash with an uncaught DuckDB constraint violation
    instead of a friendly error."""
    _seed(db)
    subs = {s["name"]: s for s in transaction_reads.get_subcategories() if s["parent_name"] == "Food & Drink"}
    groceries_id = subs["Groceries"]["id"]

    at = _app("settings")
    settings_tab = at
    edit_btn = next(b for b in settings_tab.button if b.key == f"es_{groceries_id}")
    edit_btn.click().run()

    settings_tab2 = at
    name_input = next(ti for ti in settings_tab2.text_input if ti.label == "Name")
    name_input.set_value("Restaurants")  # already exists under Food & Drink
    parent_select = next(sb for sb in settings_tab2.selectbox if sb.label == "Parent category")
    parent_select.set_value(parent_select.value)
    save_btn = next(b for b in settings_tab2.button if b.label == "Save" and b.proto.type == "primary")
    save_btn.click().run()

    assert not at.exception
    settings_tab3 = at
    assert any("already exists" in e.value for e in settings_tab3.error)
    subs_after = {s["id"]: s["name"] for s in transaction_reads.get_subcategories()}
    assert subs_after[groceries_id] == "Groceries", "the rename must not have gone through"


def test_settings_rename_parent_carries_over_custom_role(db):
    """Regression test: renaming a parent category re-creates it under a new
    id (DuckDB FK constraints block updating a referenced row's name in
    place) -- the old id's role override used to get left behind, silently
    resetting a custom category's role back to its default on every rename."""
    _seed(db)
    parents = {p["name"]: p for p in transaction_reads.get_parents()}
    health_id = parents["Health"]["id"]
    taxonomy_edit.set_parent_role(health_id, "excluded")

    at = _app("settings")
    settings_tab = at
    rename_btn = next(b for b in settings_tab.button if b.key == f"ep_{health_id}")
    rename_btn.click().run()

    settings_tab2 = at
    name_input = next(ti for ti in settings_tab2.text_input if ti.label == "New name")
    name_input.set_value("Health & Wellness")
    save_btn = next(b for b in settings_tab2.button if b.label == "Save" and b.proto.type == "primary")
    save_btn.click().run()

    assert not at.exception
    parents_after = {p["name"]: p for p in transaction_reads.get_parents()}
    assert "Health & Wellness" in parents_after
    assert parents_after["Health & Wellness"]["role"] == "excluded"


def test_settings_rename_parent_to_existing_name_shows_error_not_silent_merge(db):
    """Regression test: renaming a parent to a name that already belongs to a
    different parent used to silently merge the two categories together (via
    upsert_parent's get-or-create), re-pointing all of the renamed parent's
    subcategories and transactions into the other one with zero warning."""
    _seed(db)
    parents = {p["name"]: p for p in transaction_reads.get_parents()}
    health_id = parents["Health"]["id"]

    at = _app("settings")
    settings_tab = at
    rename_btn = next(b for b in settings_tab.button if b.key == f"ep_{health_id}")
    rename_btn.click().run()

    settings_tab2 = at
    name_input = next(ti for ti in settings_tab2.text_input if ti.label == "New name")
    name_input.set_value("Income")  # already exists as a different parent
    save_btn = next(b for b in settings_tab2.button if b.label == "Save" and b.proto.type == "primary")
    save_btn.click().run()

    assert not at.exception
    settings_tab3 = at
    assert any("already exists" in e.value for e in settings_tab3.error)
    parents_after = {p["name"] for p in transaction_reads.get_parents()}
    assert "Health" in parents_after, "Health must still exist, unmerged"


def test_overview_actual_income_excludes_refunds(db):
    """Regression test: the comparison table's "Standard" Income counts every
    positive-amount transaction, including refunds. The role-based "Actual"
    Income column should exclude them by default."""
    database_functions._seed_taxonomy()  # seeds default taxonomy incl. Refunds -> excluded
    write_to_db([
        {
            "id": "tx_refund", "payload": {"data": {
                "amount": 500, "currency": "GBP", "description": "Refund",
                "category": "eating_out", "merchant": {"name": "Caffe Nero"},
                "counterparty": {"name": ""}, "is_load": False,
                "created": "2026-01-10T10:00:00Z", "settled": "2026-01-10T10:00:00Z",
            }},
            "user_context": "refund", "skipped": False,
            "received_at": "2026-01-10T10:00:00", "enriched_at": "2026-01-10T10:00:01",
        },
        {
            "id": "tx_salary", "payload": {"data": {
                "amount": 200000, "currency": "GBP", "description": "Salary",
                "category": "income", "merchant": None,
                "counterparty": {"name": ""}, "is_load": False,
                "created": "2026-01-11T10:00:00Z", "settled": "2026-01-11T10:00:00Z",
            }},
            "user_context": "salary", "skipped": False,
            "received_at": "2026-01-11T10:00:00", "enriched_at": "2026-01-11T10:00:01",
        },
    ])
    update_classification("tx_refund", "Income", "Refunds", 1.0, "test")
    update_classification("tx_salary", "Income", "Salary", 1.0, "test")

    at = _app()
    overview_tab = at  # "All time" is the default preset, covers both seeded dates

    assert _has_card(overview_tab, "All money in", "£2,005.00")
    assert _has_card(overview_tab, "Income", "£2,000.00")


def test_overview_chart_metric_selector_switches_without_crash(db):
    _seed(db)
    at = _app()
    overview_tab = at
    metric_select = next(sb for sb in overview_tab.selectbox if sb.key == "overview_outgoing_metric")
    metric_select.set_value("Invested").run()
    assert not at.exception


def test_empty_date_range_says_no_payments_instead_of_showing_zero_cards(db):
    """A range with no payments shows one line, not £0.00 cards that read as a real result.
    A range with payments still shows the cards."""
    _seed_date_spread(db)  # payments on 2026-01-05, 03-10, 06-20 and 09-25
    at = _app()
    at.sidebar.date_input(key="date_from").set_value(date(2026, 4, 1)).run()
    at.sidebar.date_input(key="date_to").set_value(date(2026, 5, 31)).run()

    assert not at.exception
    assert any(i.value == "No payments in this range." for i in at.info)
    assert not any("£0.00" in md.value for md in at.markdown)  # no zero cards
    assert not any("transactions ·" in c.value for c in at.caption)
    # Only the cards are skipped: both metric selectboxes, both breakdown charts
    # (each says it has nothing in range) and the Monthly breakdown still render.
    outgoing = at.selectbox(key="overview_outgoing_metric")
    incoming = at.selectbox(key="overview_incoming_metric")
    assert outgoing.value and incoming.value
    assert any(i.value == f"No {outgoing.value.lower()} in range." for i in at.info)
    assert any(i.value == f"No {incoming.value.lower()} in range." for i in at.info)
    assert any(exp.label == "Monthly breakdown (Actual)" for exp in at.expander)

    at.sidebar.date_input(key="date_from").set_value(date(2026, 1, 5)).run()  # the first payment
    at.sidebar.date_input(key="date_to").set_value(date(2026, 9, 25)).run()  # the last payment

    assert not at.exception
    assert not any(i.value == "No payments in this range." for i in at.info)
    assert any("transactions" in c.value for c in at.caption)
    assert not _has_card(at, "Spend", "£0.00")  # the populated range shows a real Spend


def test_monthly_tables_name_their_basis_and_share_one_savings_pots_name(db):
    """The Overview's monthly breakdown says it is Actual, and the share of income
    put into savings pots has one name and one help text on the Overview and Over
    Time, so two near-identical rate columns are not shown."""
    _seed_investment_and_saving(db)  # Invested £250.00 and Saved £500.00, both in Oct 2026 (asserted above)
    write_to_db([{"id": "tx_salary_oct", "payload": {"data": {
        "amount": 200000, "currency": "GBP", "description": "Salary",
        "category": "income", "merchant": None,
        "counterparty": {"name": ""}, "is_load": False,
        "created": "2026-10-01T10:00:00Z", "settled": "2026-10-01T10:00:00Z",
    }}, "user_context": "salary", "skipped": False,
     "received_at": "2026-10-01T10:00:00", "enriched_at": "2026-10-01T10:00:01"}])
    update_classification("tx_salary_oct", "Income", "Salary", 1.0, "test")  # £2,000.00 Actual Income (as in the refund test)
    pots = "Saved into savings pots, as a share of Income. Blank when there was no income that month."
    overview = _app()
    assert any(exp.label == "Monthly breakdown (Actual)" for exp in overview.expander)
    # The Actual cards, as the existing tests assert them, match the monthly table's October row.
    assert _has_card(overview, "Income", "£2,000.00")
    assert _has_card(overview, "Invested", "£250.00")
    assert _has_card(overview, "Saved", "£500.00")
    frame = next(d for d in overview.dataframe if "Saved %" in d.value.columns)
    oct_row = frame.value.set_index("Month").loc["2026-10"]
    assert oct_row["Income"] == 2000.0
    assert oct_row["Invested"] == 250.0
    assert oct_row["Saved"] == 500.0
    assert oct_row["Net"] == 2000.0
    assert oct_row["Net %"] == 100.0
    assert oct_row["Saved %"] == 25.0  # the same figure the old "Saved Rate" column showed
    assert "Saved Rate" not in frame.value.columns
    assert json.loads(frame.proto.columns)["Saved %"]["help"] == pots
    over_time = _app("over_time")
    frame = next(d for d in over_time.dataframe if "Saved %" in d.value.columns)
    assert "Saved Rate" not in frame.value.columns
    assert json.loads(frame.proto.columns)["Saved %"]["help"] == pots




def test_overview_shows_each_figures_basis_as_visible_text(db):
    """Each section names how it counts, in the page's text, and the monthly table says it is on the Actual basis."""
    _seed(db)

    at = _app()

    # Each section heading is one markdown block: the title span, then the subtitle span.
    standard = [md.value for md in at.markdown if ">All money in and out</span>" in md.value]
    actual = [md.value for md in at.markdown if ">Actual</span>" in md.value]
    assert len(standard) == 1, [md.value for md in at.markdown]
    assert len(actual) == 1, [md.value for md in at.markdown]
    assert ">counted by amount sign alone</span>" in standard[0], standard[0]
    assert ">counted by category role</span>" in actual[0], actual[0]

    captions = [c.value for c in at.caption]
    assert ("Actual basis: Income and Spend count by category role, as the Actual cards do. "
            "Net and Net % follow from them.") in captions, captions


def test_actual_comes_first_and_all_money_in_and_out_is_its_own_section(db):
    """Actual is the headline, so its cards come before the all-money section. Every payment counts in
    All money out, including the £250 invested and £500 saved, while Actual Spend stays £0."""
    _seed_investment_and_saving(db)
    at = _app()
    assert not at.exception
    headings = [md.value for md in at.markdown]
    actual_at = next(i for i, v in enumerate(headings) if ">Actual</span>" in v)
    all_at = next(i for i, v in enumerate(headings) if ">All money in and out</span>" in v)
    assert actual_at < all_at
    assert _has_card(at, "All money out", "£750.00")
    assert _has_card(at, "Spend", "£0.00")


def test_sent_summaries_are_listed_and_a_difference_is_named_not_hidden(db):
    """Each sent summary sits beside the Overview's figure for its period. A period with no payments and sent
    zeros matches; a sent figure the page no longer gives is named as a difference, not hidden."""
    _seed(db)
    db.execute("INSERT INTO summaries (period, period_key, total_spend, total_income, net, total_invested, total_saved, sent_at) "
               "VALUES ('month', '2020-01', 0, 0, 0, 0, 0, '2020-02-01 09:00+00'), "
               "('month', '2020-02', 999, 0, -999, 0, 0, '2020-03-01 09:00+00')")
    at = _app()
    assert not at.exception
    table = next(d.value for d in at.dataframe if "Check" in d.value.columns)
    assert dict(zip(table["Key"], table["Check"])) == {"2020-01": "Matches", "2020-02": "Differs: Spend, Net"}
    assert table.loc[table["Key"] == "2020-02", "Spend sent"].iloc[0] == 999
    assert table.loc[table["Key"] == "2020-02", "Spend now"].iloc[0] == 0


def test_overview_shows_no_problem_line_when_nothing_has_failed(db):
    _seed(db)
    db.execute("INSERT INTO runs (started_at, status) VALUES (now() - INTERVAL '30 days', 'problems'), "
               "(now() - INTERVAL '1 day', 'ok')")
    ok = json.dumps([{"severity": "ok", "title": "all clear", "detail": ""}])
    db.execute("INSERT INTO check_reports (check_name, run_at, status, findings) VALUES "
               "('health', now(), 'ok', %s::jsonb)", [ok])

    at = _app()

    assert not [w.value for w in at.warning if "See Activity" in w.value or "check:" in w.value]


def test_overview_links_to_queue_while_payments_are_unclassified(db):
    """The unclassified count on the Overview links to Queue, where it is sorted; once every payment has a category, the caption is the count alone."""
    database_functions._seed_taxonomy()
    insert_transaction(database_functions.get_con(), "tx_unclass", amount=-12.5,
                       created_at="2026-01-15T10:00:00", merchant_name="Corner Shop")

    at = _app()

    links = [el for el in at.get("page_link") if "Sort them on Queue" in str(el.proto)]
    assert links, "the Overview should link to Queue while a payment is unclassified"
    assert any("1 unclassified" in str(el.proto) for el in links)
    assert [el.proto.page for el in links] == ["queue"], "the link should point at the Queue page"
    assert not any("0 unclassified" in c.value for c in at.caption)

    update_classification("tx_unclass", "Groceries", "Supermarket", 0.9, "test")
    st.cache_data.clear()
    at = _app()

    assert not [el for el in at.get("page_link") if "Sort them on Queue" in str(el.proto)]
    assert any("0 unclassified" in c.value for c in at.caption)


def test_show_unclassified_off_hides_rows_from_the_list_but_not_from_the_cards(db):
    """The toggle only hides unclassified rows from lists; the Spend card counts every payment, as the sent summary does."""
    database_functions._seed_taxonomy()
    con = database_functions.get_con()
    insert_transaction(con, "tx_sorted", amount=-10.0, created_at="2026-01-15T10:00:00", merchant_name="Corner Shop")
    insert_transaction(con, "tx_unsorted", amount=-40.0, created_at="2026-01-16T10:00:00", merchant_name="Market Stall")
    update_classification("tx_sorted", "Groceries", "Supermarket", 0.9, "test")

    for page in ("overview", "transactions"):
        at = _app(page)
        at.sidebar.checkbox[[c.label for c in at.sidebar.checkbox].index("Show unclassified")].uncheck().run()
        if page == "overview":
            assert _has_card(at, "Spend", "£50.00"), "the card must count the unclassified payment with the toggle off"
        else:
            assert _txn_count(at) == "1 transactions", "the table must hide the unclassified payment"

    at = _app("transactions")
    assert _txn_count(at) == "2 transactions"


def test_category_drilldown_shows_invested_not_spend_for_investments(db):
    """Regression test: Category Drill-Down used to compute Total Spend/Total
    Income purely from amount sign, so drilling into "Investments" (a negative
    amount) showed a misleading "Total Spend" figure instead of "Invested"."""
    database_functions._seed_taxonomy()
    write_to_db([{
        "id": "tx_isa", "payload": {"data": {
            "amount": -30000, "currency": "GBP", "description": "ISA",
            "category": "investment", "merchant": None,
            "counterparty": {"name": ""}, "is_load": False,
            "created": "2026-01-10T10:00:00Z", "settled": "2026-01-10T10:00:00Z",
        }},
        "user_context": "isa", "skipped": False,
        "received_at": "2026-01-10T10:00:00", "enriched_at": "2026-01-10T10:00:01",
    }])
    update_classification(
        "tx_isa", "Investments", "Stocks & Shares ISA Contributions", 1.0, "test"
    )

    at = _app("drill_down")
    drill_tab = at
    cat_select = next(sb for sb in drill_tab.selectbox if sb.label == "Select parent category")
    cat_select.set_value("Investments").run()

    drill_tab2 = at
    assert not at.exception
    assert _has_card(drill_tab2, "Invested", "£300.00")
    assert _has_card(drill_tab2, "Spend", "£0.00")


def test_top_merchants_search_filters_results(db):
    database_functions._seed_taxonomy()
    write_to_db([
        {"id": "tx_tesco", "payload": {"data": {
            "amount": -1000, "currency": "GBP", "description": "shop",
            "category": "groceries", "merchant": {"name": "Tesco"},
            "counterparty": {"name": ""}, "is_load": False,
            "created": "2026-01-10T10:00:00Z", "settled": "2026-01-10T10:00:00Z",
        }}, "user_context": "shop", "skipped": False,
         "received_at": "2026-01-10T10:00:00", "enriched_at": "2026-01-10T10:00:01"},
        {"id": "tx_asda", "payload": {"data": {
            "amount": -2000, "currency": "GBP", "description": "shop",
            "category": "groceries", "merchant": {"name": "Asda"},
            "counterparty": {"name": ""}, "is_load": False,
            "created": "2026-01-11T10:00:00Z", "settled": "2026-01-11T10:00:00Z",
        }}, "user_context": "shop", "skipped": False,
         "received_at": "2026-01-11T10:00:00", "enriched_at": "2026-01-11T10:00:01"},
    ])

    at = _app("merchants")
    merchants_tab = at
    search_box = next(ti for ti in merchants_tab.text_input if ti.key == "merchant_search")
    search_box.set_value("Tesco").run()

    merchants_tab2 = at
    assert not at.exception
    assert any("All Merchants (1)" in s.value for s in merchants_tab2.subheader)


def test_inbound_and_outbound_transfers_match_between_overview_and_drilldown(db):
    """Regression test for the actual bug reported: Category Drill-Down showed
    £674 for Outbound Transfer (correct, computed per-subcategory), but
    Overview's "Transferred / Excluded" showed only £134 -- summing the
    Outbound (-674) and Inbound (+540) transfers together before taking abs()
    let them net to -134 first. Both should agree on £674 (Outbound only,
    since Overview's figure is now outgoing-only)."""
    database_functions._seed_taxonomy()
    write_to_db([
        {"id": "tx_out", "payload": {"data": {
            "amount": -67400, "currency": "GBP", "description": "Outbound",
            "category": "transfer", "merchant": None, "counterparty": {"name": ""},
            "is_load": False, "created": "2026-01-10T10:00:00Z", "settled": "2026-01-10T10:00:00Z",
        }}, "user_context": "transfer out", "skipped": False,
         "received_at": "2026-01-10T10:00:00", "enriched_at": "2026-01-10T10:00:01"},
        {"id": "tx_in", "payload": {"data": {
            "amount": 54000, "currency": "GBP", "description": "Inbound",
            "category": "transfer", "merchant": None, "counterparty": {"name": ""},
            "is_load": False, "created": "2026-01-11T10:00:00Z", "settled": "2026-01-11T10:00:00Z",
        }}, "user_context": "transfer in", "skipped": False,
         "received_at": "2026-01-11T10:00:00", "enriched_at": "2026-01-11T10:00:01"},
    ])
    update_classification("tx_out", "Transfers", "Outbound Transfer", 1.0, "test")
    update_classification("tx_in", "Transfers", "Inbound Transfer", 1.0, "test")

    at = _app("drill_down")
    cat_select = next(sb for sb in at.selectbox if sb.label == "Select parent category")
    cat_select.set_value("Transfers").run()
    assert not at.exception
    assert _has_card(at, "Excluded out", "£674.00")

    at.switch_page("views/overview.py").run()
    assert _has_card(at, "Excluded out", "£674.00")


def _seed_two_merchants(db):
    """Two spend transactions with distinct payees -- one reporting a
    merchant_name, one reporting only a counterparty_name (the direct-debit
    shape), so the exclude filter is exercised against both sides of
    merchant_display_name()'s fallback."""
    database_functions._seed_taxonomy()
    write_to_db([
        {"id": "tx_tesco", "payload": {"data": {
            "amount": -999, "currency": "GBP", "description": "Weekly shop",
            "category": "groceries", "merchant": {"name": "Tesco"},
            "counterparty": {"name": ""}, "is_load": False,
            "created": "2026-01-15T10:00:00Z", "settled": "2026-01-15T10:00:00Z",
        }}, "user_context": "weekly shop", "skipped": False,
         "received_at": "2026-01-15T10:00:00", "enriched_at": "2026-01-15T10:00:01"},
        {"id": "tx_rent", "payload": {"data": {
            "amount": -50000, "currency": "GBP", "description": "DD RENT",
            "category": "bills", "merchant": {"name": ""},
            "counterparty": {"name": "Landlord"}, "is_load": False,
            "created": "2026-01-16T10:00:00Z", "settled": "2026-01-16T10:00:00Z",
        }}, "user_context": "monthly rent", "skipped": False,
         "received_at": "2026-01-16T10:00:00", "enriched_at": "2026-01-16T10:00:01"},
    ])


def _txn_count(at) -> str:
    """'N transactions' for the currently filtered set, read off the
    Transactions tab's 'Edit transactions (N)' heading -- the most direct read
    of what the filters actually did."""
    heading = next(s.value for s in at.subheader if s.value.startswith("Edit transactions ("))
    return f"{heading.removeprefix('Edit transactions (').removesuffix(')')} transactions"


def test_exclude_merchant_offers_counterparty_only_payees(db):
    """The exclude multiselect must list payees that only ever populate
    counterparty_name (direct debits), not just card merchants."""
    _seed_two_merchants(db)
    at = _app()
    options = at.sidebar.multiselect(key="exclude_merchants").options
    assert "Tesco" in options
    assert "Landlord" in options


def test_exclude_merchant_removes_matching_transactions(db):
    _seed_two_merchants(db)
    at = _app("transactions")
    assert _txn_count(at) == "2 transactions"

    at.sidebar.multiselect(key="exclude_merchants").set_value(["Tesco"]).run()
    assert not at.exception
    assert _txn_count(at) == "1 transactions"


def test_exclude_counterparty_only_payee_removes_its_transactions(db):
    """Regression guard for the merchant_name='' fallback: excluding a
    direct-debit payee must actually filter it out, not silently match nothing."""
    _seed_two_merchants(db)
    at = _app("transactions")
    at.sidebar.multiselect(key="exclude_merchants").set_value(["Landlord"]).run()
    assert not at.exception
    assert _txn_count(at) == "1 transactions"


def test_search_matches_counterparty_only_payees(db):
    """Regression test: the sidebar search box checked description, user_context
    and merchant_name, but not counterparty_name -- so searching for a direct
    debit's payee (a bill, rent, an HMRC-style payment) found nothing at all,
    even though the same term matches via database_functions.search()."""
    _seed_two_merchants(db)
    at = _app("transactions")
    assert _txn_count(at) == "2 transactions"
    at.sidebar.text_input[0].set_value("Landlord").run()
    assert not at.exception
    assert _txn_count(at) == "1 transactions"


def test_biggest_transaction_card_shows_counterparty_not_unknown(db):
    """Regression test: the "fun facts" cards used raw merchant_name, so the
    £500 rent direct debit (bigger than the £9.99 Tesco card payment) showed
    up as "Unknown" instead of "Landlord" -- and before the NaN-safe rewrite,
    `merchant_display_name()` returning NaN for a missing payee would have
    made `nan or description` skip the description fallback too (NaN is
    truthy in Python), the same trap that broke clearing a transaction's
    category in the Reclassify editor."""
    _seed_two_merchants(db)
    at = _app("transactions")
    txns_tab = at
    assert not at.exception
    # The counterparty is the Biggest Transaction card's definition, which opens in its popover (not the card).
    assert any(md.value.startswith("Landlord on ") for md in txns_tab.markdown)
    assert not any("Unknown on " in md.value for md in txns_tab.markdown)
    assert _has_card(txns_tab, "Unique Merchants", "2")


def test_exclude_by_id_accepts_newline_and_comma_separated_ids(db):
    """IDs get pasted in from a CSV or copied one-per-line off the table, so
    both separators (and stray whitespace) have to parse the same way."""
    _seed_two_merchants(db)
    at = _app("transactions")

    at.sidebar.text_area(key="exclude_ids").set_value("tx_tesco").run()
    assert not at.exception
    assert _txn_count(at) == "1 transactions"

    at.sidebar.text_area(key="exclude_ids").set_value(" tx_tesco , tx_rent ").run()
    assert not at.exception
    assert _txn_count(at) == "0 transactions"

    at.sidebar.text_area(key="exclude_ids").set_value("tx_tesco\n\ntx_rent\n").run()
    assert not at.exception
    assert _txn_count(at) == "0 transactions"


def test_unknown_exclude_id_leaves_data_untouched(db):
    """A typo'd or stale ID should be a no-op, never an exception."""
    _seed_two_merchants(db)
    at = _app("transactions")
    at.sidebar.text_area(key="exclude_ids").set_value("tx_does_not_exist").run()
    assert not at.exception
    assert _txn_count(at) == "2 transactions"


def test_manual_backup_button_writes_a_backup(db):
    """End-to-end wiring check: the Settings tab's backup button must actually
    save a copy of every table."""
    _seed(db)
    at = _app("settings")
    assert backups.list_backups() == []

    settings_tab = at
    next(b for b in settings_tab.button if b.label == "Back up now").click().run()

    assert not at.exception
    found = backups.list_backups()
    assert len(found) == 1
    assert (found[0] / "transactions_raw.parquet").is_file()

    # The listing must say what was actually saved, not just that a backup
    # happened -- the seed holds exactly one transaction.
    summary = next(
        md.value for md in at.markdown if "Latest backup" in md.value
    )
    assert "1 transactions" in summary


def _settings_button(at, label: str):
    return next(b for b in at.button if b.label == label)


def test_backup_delete_requires_confirmation(db):
    """Deleting a backup throws away a safety net, so the first click must only
    ask -- matching how the rest of the app handles destructive actions."""
    _seed(db)
    at = _app("settings")
    _settings_button(at, "Back up now").click().run()
    assert len(backups.list_backups()) == 1

    _settings_button(at, "Delete backup").click().run()

    assert not at.exception
    assert len(backups.list_backups()) == 1, "must not delete on the first click"
    assert any("cannot be recovered" in w.value for w in at.warning)


def test_backup_delete_confirmed_removes_it(db):
    _seed(db)
    at = _app("settings")
    _settings_button(at, "Back up now").click().run()
    _settings_button(at, "Delete backup").click().run()
    _settings_button(at, "Yes, delete it").click().run()

    assert not at.exception
    assert backups.list_backups() == []


def test_backup_delete_can_be_cancelled(db):
    _seed(db)
    at = _app("settings")
    _settings_button(at, "Back up now").click().run()
    before = backups.list_backups()

    _settings_button(at, "Delete backup").click().run()
    next(b for b in at.button if b.key == "confirm_del_backup_no").click().run()
    # AppTest does not follow the st.rerun() the Cancel handler triggers -- the
    # captured tree is the one rendered up to that call, which still holds the
    # confirmation. One more run() gives the tree the browser would show.
    at.run()

    assert not at.exception
    assert backups.list_backups() == before
    assert not any("cannot be recovered" in w.value for w in at.warning)


def test_backup_delete_warns_when_it_is_the_only_one(db):
    _seed(db)
    at = _app("settings")
    _settings_button(at, "Back up now").click().run()
    _settings_button(at, "Delete backup").click().run()

    warning = next(w.value for w in at.warning if "cannot be recovered" in w.value)
    assert "only backup" in warning


def _seed_date_spread(db):
    """Four transactions spread across the year, so a custom date range can
    actually narrow the result set instead of just returning everything."""
    database_functions._seed_taxonomy()
    write_to_db([
        {"id": f"tx_{i:03}", "payload": {"data": {
            "amount": -100 - i, "currency": "GBP", "description": f"Txn {i}",
            "category": "groceries", "merchant": {"name": "Tesco"},
            "counterparty": {"name": ""}, "is_load": False,
            "created": f"{day}T10:00:00", "settled": f"{day}T10:00:00",
        }}, "user_context": f"txn {i}", "skipped": False,
         "received_at": f"{day}T10:00:00", "enriched_at": f"{day}T10:00:01"}
        for i, day in enumerate(["2026-01-05", "2026-03-10", "2026-06-20", "2026-09-25"])
    ])


class TestDateRangeFilter:
    """Regression tests for the combined st.date_input range picker, which could
    visually close or reset after the first click before a second date was
    chosen -- looking exactly like the date filter breaking. Replaced with two
    independent date_input boxes, each of which only ever holds one date."""

    def test_two_separate_clicks_narrow_the_range(self, db):
        """The real sequence a user hits: set the start box, rerun (as
        Streamlit does after every widget interaction), then set the end box --
        never a single combined tuple."""
        _seed_date_spread(db)
        at = _app("transactions")
        assert _txn_count(at) == "4 transactions"

        at.sidebar.date_input(key="date_from").set_value(date(2026, 2, 1)).run()
        assert not at.exception
        at.sidebar.date_input(key="date_to").set_value(date(2026, 8, 1)).run()
        assert not at.exception
        assert _txn_count(at) == "2 transactions"

    def test_start_and_end_are_sorted_regardless_of_which_box_holds_which(self, db):
        """The combined widget used to enforce start <= end itself; two
        independent boxes don't, so the app must sort them rather than let a
        reversed pick silently return nothing (or everything)."""
        _seed_date_spread(db)
        at = _app("transactions")

        at.sidebar.date_input(key="date_from").set_value(date(2026, 8, 1)).run()
        at.sidebar.date_input(key="date_to").set_value(date(2026, 2, 1)).run()

        assert not at.exception
        assert _txn_count(at) == "2 transactions"

    def test_changing_the_preset_updates_both_boxes(self, db):
        """"This month" is computed from the real date.today(), not the seed
        data's fixed range, so its exact value depends on when this test
        happens to run -- but it must always end up clamped into
        [min_date, max_date] rather than crashing (regression: date_input
        rejects a default value outside its own min/max, which "This month"
        hits every time the real calendar rolls past the latest transaction
        actually on record -- i.e. the start of every month, until that
        month's first transaction lands)."""
        _seed_date_spread(db)
        at = _app("transactions")
        at.sidebar.date_input(key="date_from").set_value(date(2026, 2, 1)).run()
        at.sidebar.date_input(key="date_to").set_value(date(2026, 8, 1)).run()
        assert _txn_count(at) == "2 transactions"

        at.sidebar.radio(key="date_preset").set_value("This month").run()

        assert not at.exception
        min_date, max_date = date(2026, 1, 5), date(2026, 9, 25)  # _seed_date_spread's range
        expected_from = min(max(date.today().replace(day=1), min_date), max_date)
        assert at.sidebar.date_input(key="date_from").value == expected_from
        assert min_date <= at.sidebar.date_input(key="date_to").value <= max_date

    def test_reset_button_reverts_manual_edits_to_the_current_preset(self, db):
        _seed_date_spread(db)
        at = _app("transactions")
        at.sidebar.date_input(key="date_from").set_value(date(2026, 2, 1)).run()
        at.sidebar.date_input(key="date_to").set_value(date(2026, 8, 1)).run()
        assert _txn_count(at) == "2 transactions"

        reset_btn = next(b for b in at.sidebar.button if b.label == "Reset date range")
        reset_btn.click().run()

        assert not at.exception
        assert _txn_count(at) == "4 transactions"


def _seed_investment_and_saving(db):
    """One real investment contribution and one savings-pot deposit, same
    month, same magnitude-adjacent but distinct amounts so a sum-together bug
    is unmistakable (£250 + £500 = £750, nothing in the real figures)."""
    database_functions._seed_taxonomy()
    write_to_db([
        {"id": "tx_invest", "payload": {"data": {
            "amount": -25000, "currency": "GBP", "description": "212TRW2R2212T",
            "category": "general", "merchant": None, "counterparty": {"name": "Trading 212"},
            "is_load": False, "created": "2026-10-19T12:13:26Z", "settled": "2026-10-19T12:13:26Z",
        }}, "user_context": "Invested into HSBC MSCI world", "skipped": False,
         "received_at": "2026-10-19T12:13:27", "enriched_at": "2026-10-19T12:14:32"},
        {"id": "tx_save", "payload": {"data": {
            "amount": -50000, "currency": "GBP", "description": "pot_0000B7cenLixHWSDlwwxKD",
            "category": "general", "merchant": None, "counterparty": {}, "scheme": "uk_retail_pot",
            "is_load": False, "created": "2026-10-15T09:44:43Z", "settled": "2026-10-15T09:44:43Z",
        }}, "user_context": "Moved into savings pot", "skipped": False,
         "received_at": "2026-10-15T09:44:44", "enriched_at": "2026-10-15T09:45:00"},
    ])
    invest_parent = subcategory_profiles.upsert_parent("Investments")
    invest_sub = subcategory_profiles.upsert_subcategory("General Investment Account Contributions", invest_parent)
    taxonomy_edit.set_parent_role(invest_parent, "investment")
    save_parent = subcategory_profiles.upsert_parent("Savings")
    save_sub = subcategory_profiles.upsert_subcategory("Deposit", save_parent)
    taxonomy_edit.set_parent_role(save_parent, "saving")
    update_classification("tx_invest", "Investments", "General Investment Account Contributions", None, "test")
    update_classification("tx_save", "Savings", "Deposit", None, "test")


class TestInvestedAndSavedStayNumericallySeparate:
    """The exact regression this role exists to prevent: a real investment
    contribution and a savings-pot deposit must never be combined under one
    figure, even though they're mechanically identical (both excluded from
    Actual Spend/Income, both tracked as their own outgoing-only total)."""

    def test_overview_cards_show_each_figure_separately_not_summed(self, db):
        _seed_investment_and_saving(db)
        at = _app()
        assert not at.exception
        overview = at
        assert _has_card(overview, "Invested", "£250.00")
        assert _has_card(overview, "Saved", "£500.00")
        assert not _has_card(overview, "Invested", "£750.00")
        assert not _has_card(overview, "Saved", "£750.00")

    def test_actual_spend_and_net_are_unaffected_by_either(self, db):
        """Both roles are excluded from Actual Spend/Income/Net entirely --
        neither a contribution nor a pot deposit is real spend."""
        _seed_investment_and_saving(db)
        at = _app()
        overview = at
        assert _has_card(overview, "Spend", "£0.00")
        assert _has_card(overview, "Net", "£0.00")

    def test_category_drill_down_keeps_them_on_separate_cards(self, db):
        _seed_investment_and_saving(db)
        at = _app("drill_down")
        drill = at
        drill.selectbox(key="drill_selected_category").set_value("Investments").run()
        assert _has_card(at, "Invested", "£250.00")
        assert not _has_card(at, "Saved", "£500.00"), \
            "the Investments drill-down must not show the Savings figure at all"

        drill.selectbox(key="drill_selected_category").set_value("Savings").run()
        assert _has_card(at, "Saved", "£500.00")
        assert not _has_card(at, "Invested", "£250.00"), \
            "the Savings drill-down must not show the Investments figure at all"

    def test_the_outgoing_breakdown_dropdown_offers_saved_as_its_own_metric(self, db):
        _seed_investment_and_saving(db)
        at = _app()
        options = at.selectbox(key="overview_outgoing_metric").options
        assert "Saved" in options and "Invested" in options

    def test_monthly_breakdown_table_has_both_as_separate_columns(self, db):
        _seed_investment_and_saving(db)
        at = _app()
        df = at.dataframe[0].value
        assert "Invested" in df.columns and "Saved" in df.columns
        row = df.iloc[0]
        assert row["Invested"] == 250 and row["Saved"] == 500

    def test_monthly_breakdown_table_nets_a_withdrawal_against_a_deposit(self, db):
        """Regression test: this table has its own separate computation from
        the Overview summary cards above it (a hand-rolled per-row apply/
        groupby, not the same masks) -- it must not silently disagree with
        the now-netted Saved card just above it on the same tab."""
        _seed_saving_deposit_and_withdrawal(db)
        at = _app()
        df = at.dataframe[0].value
        row = df.iloc[0]
        assert row["Saved"] == 300

    def test_standard_row_omits_the_roles_it_never_populates(self, db):
        """Invested/Saved/Transferred have no Standard-side value at all (that
        money is just folded into Standard Spend by amount sign), so the
        Standard row shows only Income/Spend/Net/Net % -- it must not
        render a dead card stuck permanently on '—'."""
        _seed_investment_and_saving(db)
        at = _app()
        overview = at
        assert not _has_card(overview, "Invested", "—")
        assert not _has_card(overview, "Saved", "—")
        assert not _has_card(overview, "Excluded out", "—")
        assert _has_card(overview, "Invested", "£250.00")
        assert _has_card(overview, "Saved", "£500.00")


def _seed_saving_deposit_and_withdrawal(db):
    """A £500 pot deposit and a later £200 withdrawal, same role -- the same
    pot cycling, so Saved should report the net £300.00, not vanish or split
    into separate Outgoing/Incoming cards."""
    database_functions._seed_taxonomy()
    write_to_db([
        {"id": "tx_deposit", "payload": {"data": {
            "amount": -50000, "currency": "GBP", "description": "pot_0000B7cenLixHWSDlwwxKD",
            "category": "general", "merchant": None, "counterparty": {}, "scheme": "uk_retail_pot",
            "is_load": False, "created": "2026-10-15T09:44:43Z", "settled": "2026-10-15T09:44:43Z",
        }}, "user_context": "Moved into savings pot", "skipped": False,
         "received_at": "2026-10-15T09:44:44", "enriched_at": "2026-10-15T09:45:00"},
        {"id": "tx_withdrawal", "payload": {"data": {
            "amount": 20000, "currency": "GBP", "description": "pot_0000B7cenLixHWSDlwwxKD",
            "category": "general", "merchant": None, "counterparty": {}, "scheme": "uk_retail_pot",
            "is_load": False, "created": "2026-10-20T09:44:43Z", "settled": "2026-10-20T09:44:43Z",
        }}, "user_context": "Moved out of savings pot", "skipped": False,
         "received_at": "2026-10-20T09:44:44", "enriched_at": "2026-10-20T09:45:00"},
    ])
    save_parent = subcategory_profiles.upsert_parent("Savings")
    deposit_sub = subcategory_profiles.upsert_subcategory("Deposit", save_parent)
    withdrawal_sub = subcategory_profiles.upsert_subcategory("Withdrawal", save_parent)
    taxonomy_edit.set_parent_role(save_parent, "saving")
    update_classification("tx_deposit", "Savings", "Deposit", None, "test")
    update_classification("tx_withdrawal", "Savings", "Withdrawal", None, "test")


def _seed_transfer_in_and_out(db):
    """An unrelated £300 inbound transfer and £120 outbound transfer, same
    role -- these are NOT the same pot cycling (could be a friend repaying
    you and an unrelated bill payment), so Transferred/Excluded must keep
    showing them as separate Outgoing/Incoming cards rather than netting."""
    database_functions._seed_taxonomy()
    write_to_db([
        {"id": "tx_transfer_in", "payload": {"data": {
            "amount": 30000, "currency": "GBP", "description": "FROM A FRIEND",
            "category": "general", "merchant": None, "counterparty": {"name": "A Friend"},
            "is_load": False, "created": "2026-10-15T09:44:43Z", "settled": "2026-10-15T09:44:43Z",
        }}, "user_context": "Friend repaid me", "skipped": False,
         "received_at": "2026-10-15T09:44:44", "enriched_at": "2026-10-15T09:45:00"},
        {"id": "tx_transfer_out", "payload": {"data": {
            "amount": -12000, "currency": "GBP", "description": "TO LANDLORD",
            "category": "general", "merchant": None, "counterparty": {"name": "Landlord"},
            "is_load": False, "created": "2026-10-16T09:44:43Z", "settled": "2026-10-16T09:44:43Z",
        }}, "user_context": "Rent transfer", "skipped": False,
         "received_at": "2026-10-16T09:44:44", "enriched_at": "2026-10-16T09:45:00"},
    ])
    parent = subcategory_profiles.upsert_parent("Transfers")
    subcategory_profiles.upsert_subcategory("Inbound Transfer", parent)
    subcategory_profiles.upsert_subcategory("Outbound Transfer", parent)
    taxonomy_edit.set_parent_role(parent, "transfer")
    update_classification("tx_transfer_in", "Transfers", "Inbound Transfer", None, "test")
    update_classification("tx_transfer_out", "Transfers", "Outbound Transfer", None, "test")


class TestOverviewNetsSavingAndInvestmentButNotTransfers:
    """Saved/Invested net their two directions together into one card (a
    deposit and a later withdrawal are the same pot or account). Transferred/
    Excluded stays split into separate Outgoing/Incoming cards, since that
    bucket can mix genuinely unrelated inbound and outbound movements that
    would net into a misleading number."""

    def test_saved_nets_deposit_and_withdrawal_into_one_card(self, db):
        _seed_saving_deposit_and_withdrawal(db)
        at = _app()
        overview = at
        assert _has_card(overview, "Saved", "£300.00")
        assert not _has_card(overview, "Saved (Outgoing)", "£500.00")
        assert not _has_card(overview, "Saved (Incoming)", "£200.00")

    def test_transferred_excluded_still_splits_into_outgoing_and_incoming(self, db):
        _seed_transfer_in_and_out(db)
        at = _app()
        overview = at
        assert _has_card(overview, "Excluded out", "£120.00")
        assert _has_card(overview, "Excluded in", "£300.00")
        assert not _has_card(overview, "Excluded out", "£180.00"), \
            "unrelated inbound/outbound transfers must not net into a single figure"


    def test_excluded_cards_keep_fixed_short_labels(self, db):
        """Items 3: the direction is in a short fixed label, never the long
        "(Outgoing)" form, and the outgoing card reads the same with or
        without an incoming side."""
        _seed_transfer_in_and_out(db)
        both = _app()
        assert _has_card(both, "Excluded out", "£120.00")
        assert _has_card(both, "Excluded in", "£300.00")
        assert not any("(Outgoing)" in md.value or "(Incoming)" in md.value for md in both.markdown)

    def test_all_money_cards_have_their_own_colour(self, db):
        """Item 10: no All money card shares a background with an Actual card."""
        from ui import row_colors
        _seed_investment_and_saving(db)
        at = _app()
        actual = {k: v for k, v in row_colors.items() if k != "All money"}
        assert row_colors["All money"] not in actual.values()
        card = next(md.value for md in at.markdown if "All money in" in md.value and "border-left" in md.value)
        assert row_colors["All money"] in card
        assert not any(c in card for c in actual.values())

    def test_delta_pills_name_better_worse_or_no_direction(self):
        """Item 9: the pill says what the colour means."""
        from ui import _delta_badge
        assert "better" in _delta_badge(10.0, "%", "normal")
        assert "worse" in _delta_badge(-10.0, "%", "normal")
        assert "worse" in _delta_badge(10.0, "%", "inverse")
        assert "better" in _delta_badge(-10.0, "%", "inverse")
        assert "no direction" in _delta_badge(5.0, "%", "neutral")

    def test_breakdown_bars_follow_the_metric_colour(self):
        """Item 4: red is Spend only; Invested is purple, Saved teal."""
        from ui import METRIC_SCALES
        assert METRIC_SCALES["Spend"] == "Reds"
        assert METRIC_SCALES["Invested"] == "Purples"
        assert METRIC_SCALES["Saved"] == "Teal"
        assert [m for m, v in METRIC_SCALES.items() if v == "Reds"] == ["Spend"]


# ── Rules tab ─────────────────────────────────────────────────────────────────

def _add_tesco_rule(**overrides) -> int:
    rule = {"name": "Tesco", "match_field": "merchant_name", "match_type": "contains", "match_value": "tesco",
            "auto_context": "Groceries", "auto_skip": False, "subcategory_id": None}
    return rule_store.add_rule({**rule, **overrides})


def test_rules_tab_previews_and_adds_a_rule(db):
    _seed(db)
    at = _app("rules")
    at.text_input(key="rule_name").set_value("Weekly shop")
    at.text_input(key="rule_v1").set_value("tesco")
    at.text_input(key="rule_ctx").set_value("Groceries")
    at.run()

    assert not at.exception
    assert any("Would have caught 1" in md.value for md in at.markdown)
    next(b for b in at.button if b.label == "Add rule").click().run()

    assert not at.exception
    rules = rule_store.get_rules()
    assert [(r["name"], r["match_field"], r["match_type"], r["match_value"], r["auto_context"])
            for r in rules] == [("Weekly shop", "merchant_name", "contains", "tesco", "Groceries")]
    assert at.text_input(key="rule_name").value == "", "the form clears after adding"


def test_rules_tab_wont_add_a_rule_that_does_nothing(db):
    _seed(db)
    at = _app("rules")
    at.text_input(key="rule_name").set_value("Tesco")
    at.text_input(key="rule_v1").set_value("tesco")
    at.run()

    add = next(b for b in at.button if b.label == "Add rule")
    assert add.disabled
    assert any("do something" in c.value for c in at.caption)


def test_rules_tab_edits_in_place(db):
    _seed(db)
    rule_id = _add_tesco_rule()
    at = _app("rules")
    at.button(key=f"rule_edit_{rule_id}").click().run()
    assert at.text_input(key="rule_name").value == "Tesco"

    at.text_input(key="rule_ctx").set_value("Food shop")
    at.run()
    next(b for b in at.button if b.label == "Save changes").click().run()

    assert not at.exception
    rules = rule_store.get_rules()
    assert len(rules) == 1 and rules[0]["id"] == rule_id
    assert rules[0]["auto_context"] == "Food shop"


def test_rules_tab_pauses_and_confirms_delete(db):
    _seed(db)
    rule_id = _add_tesco_rule()
    at = _app("rules")
    at.button(key=f"rule_toggle_{rule_id}").click().run()
    assert rule_store.get_rules()[0]["enabled"] is False

    at.button(key=f"rule_del_{rule_id}").click().run()
    assert rule_store.get_rules(), "not deleted before confirming"
    at.button(key=f"rule_del_yes_{rule_id}").click().run()
    assert not at.exception
    assert rule_store.get_rules() == []


def test_rules_tab_says_when_an_earlier_rule_wins(db):
    _seed(db)
    _add_tesco_rule(name="Earlier")
    at = _app("rules")
    at.text_input(key="rule_name").set_value("Later")
    at.text_input(key="rule_v1").set_value("tes")
    at.checkbox(key="rule_skip").check()
    at.run()

    assert not at.exception
    assert any("caught first by an earlier rule" in w.value for w in at.warning)


def test_rules_tab_checks_a_payment(db):
    _seed(db)
    _add_tesco_rule()
    at = _app("rules")
    at.selectbox(key="rule_check").set_value("tx_001").run()

    assert not at.exception
    assert any("Applies:" in md.value and "Tesco" in md.value for md in at.markdown)


def test_rules_tab_fills_from_a_payment(db):
    _seed(db)
    at = _app("rules")
    at.selectbox(key="rule_fill").set_value("tx_001").run()

    assert not at.exception
    assert at.selectbox(key="rule_f1").value == "merchant_name"
    assert at.text_input(key="rule_v1").value == "Tesco"
    assert at.text_input(key="rule_ctx").value == "weekly shop"


def test_last_month_is_the_whole_of_the_previous_calendar_month(db):
    """"Last month" sets the dates to the whole of the calendar month before today, whatever today is: the
    payments either side of it stay outside the range."""
    from datetime import timedelta
    database_functions._seed_taxonomy()
    today = date.today()
    last_end = today.replace(day=1) - timedelta(days=1)
    last_start = last_end.replace(day=1)
    days = [last_start - timedelta(days=5), last_start + timedelta(days=10), last_end + timedelta(days=2)]
    write_to_db([
        {"id": f"tx_lm_{i}", "payload": {"data": {
            "amount": -10 - i, "currency": "GBP", "description": "Shop", "category": "groceries",
            "merchant": {"name": "Shop"}, "counterparty": {"name": ""}, "is_load": False,
            "created": f"{day}T10:00:00", "settled": f"{day}T10:00:00",
        }}, "user_context": "shop", "skipped": False,
         "received_at": f"{day}T10:00:00", "enriched_at": f"{day}T10:00:01"}
        for i, day in enumerate(day.isoformat() for day in days)
    ])
    at = _app("transactions")
    at.sidebar.radio(key="date_preset").set_value("Last month").run()

    assert not at.exception
    assert at.sidebar.date_input(key="date_from").value == last_start
    assert at.sidebar.date_input(key="date_to").value == last_end
    assert _txn_count(at) == "1 transactions"


def test_card_figures_on_every_page_size_to_their_card(db):
    """Card figures size to their own card (container units), so a long figure
    such as "-£28,906.31" shrinks instead of being cut off. This holds on
    Overview, Over Time, Transactions, Drill-Down and Top Merchants alike (the Budget page is checked in test_budget_page.py). Whether the width
    fits on screen is checked by eye, not here."""
    _seed(db)
    update_classification("tx_001", "Food & Drink", "Groceries", 1.0, "test")
    for page in ("overview", "over_time", "transactions", "drill_down", "merchants"):
        at = _app(page)
        assert not at.exception, page
        figures = [md.value for md in at.markdown if "font-variant-numeric:tabular-nums" in md.value]
        assert figures, f"expected card figures on {page}"
        assert all("font-size:clamp(0.8rem,16cqw,1.6rem)" in value for value in figures), page
        assert all("container-type:inline-size" in value for value in figures), page


def test_bar_charts_on_overview_drill_down_and_top_merchants_grow_their_label_axis(db):
    """Long category, subcategory and merchant names must not be clipped: each chart's
    category axis has automargin on, so the plot makes room for the labels."""
    _seed(db)
    update_classification("tx_001", "Food & Drink", "Groceries", 1.0, "test")
    for page in ("overview", "drill_down", "merchants"):
        at = _app(page)
        assert not at.exception, page
        charts = [json.loads(c.proto.spec) for c in at.get("plotly_chart")]
        assert charts, f"expected a chart on {page}"
        assert all(c["layout"]["yaxis"].get("automargin") is True for c in charts), page


def test_overview_section_definitions_open_in_a_popover_not_a_hover_title(db):
    """The Actual and All money headings each have an ⓘ that opens on tap (st.popover),
    the same control the cards use, with the full definition in its body."""
    _seed(db)
    at = _app("overview")
    assert not at.exception
    for heading in ("Actual", "All money in and out"):
        md = next(m.value for m in at.markdown if f">{heading}</span>" in m.value)
        assert "title=" not in md and "ⓘ" not in md, heading
    bodies = [m.value for m in at.markdown]
    assert any(b.startswith("Each category has a role") for b in bodies)
    assert any(b.startswith("Every payment, whatever its category or role") for b in bodies)


def test_over_time_heading_names_its_lines_and_its_transferred_column_matches_the_card(db):
    """The chart heading names what its lines show (Net %, investment
    rate, net), and the Monthly Totals column for transfers uses the same
    name as the Averages card and the Overview."""
    _seed_investment_and_saving(db)
    over_time = _app("over_time")
    assert not over_time.exception

    headings = [s.value for s in over_time.subheader]
    assert "Net %, investment rate and net over time" in headings, headings
    assert "Savings & Investing Over Time" not in headings, headings

    totals = next(d for d in over_time.dataframe if "Net %" in d.value.columns)
    labels = {key: cfg.get("label", key) for key, cfg in json.loads(totals.proto.columns).items()}
    assert labels["Transferred"] == "Transferred / Excluded", labels
    assert _has_card(over_time, "Transferred / Excluded", "£0.00")


def test_over_time_counts_a_quiet_month_as_zero_in_totals_and_averages(db):
    """A month inside the date range with no transactions is a row at £0 in
    Monthly Totals, and the averages and their caption count it."""
    database_functions._seed_taxonomy()
    for tx_id, created, amount in [("tx_jan", "2026-01-15T10:00:00Z", -6000),
                                   ("tx_mar", "2026-03-10T10:00:00Z", -3000)]:
        write_to_db([{
            "id": tx_id,
            "payload": {"data": {
                "amount": amount, "currency": "GBP", "description": "Weekly shop",
                "category": "groceries", "merchant": {"name": "Tesco"},
                "counterparty": {"name": ""}, "is_load": False,
                "created": created, "settled": created,
            }},
            "user_context": "weekly shop", "skipped": False,
            "received_at": created[:19], "enriched_at": created[:19],
        }])
        update_classification(tx_id, "Food & Drink", "Groceries", 1.0, "test")

    over_time = _app("over_time")
    assert not over_time.exception

    assert "Mean across the 3 month(s) in range." in [c.value for c in over_time.caption]
    totals = next(d.value for d in over_time.dataframe if "Net %" in d.value.columns)
    feb = totals[totals["Month"] == "2026-02"].iloc[0]
    assert feb["Spend"] == 0
    assert feb["Income"] == 0
    assert totals.loc[totals["Month"] == "2026-01", "Spend"].iloc[0] == 60


def test_over_time_savings_rate_tooltip_names_the_months_it_averages(db):
    """Avg Net % skips months with no income, and its tooltip says so
    and how many months it averages. The chart's zero line is labelled for
    the Net % it sits on, not as a break-even for Net."""
    database_functions._seed_taxonomy()
    for tx_id, created, amount, category in [
        ("tx_jan_pay", "2026-01-25T10:00:00Z", 200000, "Salary"),
        ("tx_jan_shop", "2026-01-15T10:00:00Z", -6000, "Groceries"),
        ("tx_mar_shop", "2026-03-10T10:00:00Z", -3000, "Groceries"),
        ("tx_mar_pay", "2026-03-25T10:00:00Z", 200000, "Salary"),
    ]:
        write_to_db([{
            "id": tx_id,
            "payload": {"data": {
                "amount": amount, "currency": "GBP", "description": category,
                "category": "salary" if category == "Salary" else "groceries",
                "merchant": {"name": "Tesco"}, "counterparty": {"name": ""},
                "is_load": False, "created": created, "settled": created,
            }},
            "user_context": category.lower(), "skipped": False,
            "received_at": created[:19], "enriched_at": created[:19],
        }])
        if category == "Salary":
            update_classification(tx_id, "Income", "Salary", 1.0, "test")
        else:
            update_classification(tx_id, "Food & Drink", "Groceries", 1.0, "test")

    over_time = _app("over_time")
    assert not over_time.exception

    # February has no income, so the mean covers January and March only.
    tooltip = ("Mean of the monthly Net % figures for Jan 2026 and Mar 2026, the months in range "
               "that had income. Months with no income are left out.")
    bodies = [md.value for md in over_time.markdown if md.value.strip() == tooltip]
    assert len(bodies) == 1, [md.value for md in over_time.markdown if "Net % figures" in md.value]

    chart_specs = [str(el.proto.spec) for el in over_time.get("plotly_chart")]
    assert any("Net % 0%" in spec for spec in chart_specs)
    assert not any("break even" in spec for spec in chart_specs)


@pytest.mark.parametrize("page", ["ask", "budget", "subscriptions", "settings", "queue", "payment",
                                  "rules", "activity", "ai"])
def test_sidebar_is_left_out_of_pages_that_ignore_its_filters(db, page):
    """A page that takes no filters gets the full width: nothing is drawn in the sidebar."""
    _seed(db)
    at = _app(page)
    assert not at.exception
    assert not (at.sidebar.radio or at.sidebar.button or at.sidebar.date_input or at.sidebar.text_input)


@pytest.mark.parametrize("page", ["overview", "over_time", "transactions", "drill_down", "merchants"])
def test_sidebar_is_drawn_on_pages_that_use_the_filters(db, page):
    _seed(db)
    at = _app(page)
    assert not at.exception
    assert at.sidebar.radio(key="date_preset") is not None
    assert at.sidebar.date_input(key="date_from") is not None


def test_filters_survive_a_visit_to_a_page_without_the_sidebar(db):
    """Visiting Budget draws no filters; coming back must find the period as it was."""
    _seed_date_spread(db)
    at = _app("transactions")
    at.sidebar.date_input(key="date_from").set_value(date(2026, 2, 1)).run()
    at.sidebar.date_input(key="date_to").set_value(date(2026, 8, 1)).run()
    assert _txn_count(at) == "2 transactions"

    at.switch_page("views/budget.py").run()
    assert not at.exception
    at.switch_page("views/transactions.py").run()

    assert not at.exception
    assert at.sidebar.date_input(key="date_from").value == date(2026, 2, 1)
    assert _txn_count(at) == "2 transactions"


def _stepper(at, name):
    return next(b for b in at.sidebar.button if b.key == name)


def test_month_stepper_walks_one_calendar_month_at_a_time(db):
    _seed_date_spread(db)                              # payments from 2026-01-05 to 2026-09-25
    at = _app("transactions")
    assert at.sidebar.date_input(key="date_to").value == date(2026, 9, 25)
    assert _stepper(at, "month_later").disabled        # nothing after the latest month

    _stepper(at, "month_earlier").click().run()
    assert not at.exception
    assert at.sidebar.date_input(key="date_from").value == date(2026, 8, 1)
    assert at.sidebar.date_input(key="date_to").value == date(2026, 8, 31)

    _stepper(at, "month_later").click().run()
    assert at.sidebar.date_input(key="date_from").value == date(2026, 9, 1)
    assert at.sidebar.date_input(key="date_to").value == date(2026, 9, 25)   # clamped to the last payment


def test_month_stepper_stops_at_the_first_month_on_record(db):
    _seed_date_spread(db)
    at = _app("transactions")
    for _ in range(8):
        _stepper(at, "month_earlier").click().run()
    assert at.sidebar.date_input(key="date_from").value == date(2026, 1, 5)    # clamped to the first payment
    assert _stepper(at, "month_earlier").disabled


def test_reset_button_only_appears_once_the_dates_differ_from_the_preset(db):
    _seed_date_spread(db)
    at = _app("transactions")
    assert not [b for b in at.sidebar.button if b.label == "Reset date range"]
    _stepper(at, "month_earlier").click().run()
    assert [b for b in at.sidebar.button if b.label == "Reset date range"]


def test_refresh_data_is_on_every_page_and_not_in_the_sidebar(db):
    _seed(db)
    for page in ("overview", "budget", "settings"):
        at = _app(page)
        assert not at.exception
        assert [b for b in at.main.button if b.label == "Refresh data"], page
        assert not [b for b in at.sidebar.button if b.label == "Refresh data"], page


def test_export_csv_is_on_the_transactions_page_not_in_the_sidebar(db):
    _seed_date_spread(db)
    at = _app("transactions")
    assert not at.sidebar.get("download_button")
    assert at.get("download_button")


class TestInvestmentRateMatchesOverTime:
    """Item 10: the Overview's monthly table carries the same Investment Rate
    (Invested as a share of Income) that Over Time already shows for the
    same month."""

    def test_overview_and_over_time_show_the_same_investment_rate(self, db):
        database_functions._seed_taxonomy()
        write_to_db([
            {"id": "tx_inc", "payload": {"data": {
                "amount": 200000, "currency": "GBP", "description": "Salary",
                "category": "income", "merchant": None,
                "counterparty": {"name": ""}, "is_load": False,
                "created": "2026-10-05T10:00:00Z", "settled": "2026-10-05T10:00:00Z",
            }}, "user_context": "salary", "skipped": False,
             "received_at": "2026-10-05T10:00:00", "enriched_at": "2026-10-05T10:00:01"},
            {"id": "tx_invest", "payload": {"data": {
                "amount": -50000, "currency": "GBP", "description": "212TRW2R2212T",
                "category": "general", "merchant": None, "counterparty": {"name": "Trading 212"},
                "is_load": False, "created": "2026-10-19T12:13:26Z", "settled": "2026-10-19T12:13:26Z",
            }}, "user_context": "Invested into HSBC MSCI world", "skipped": False,
             "received_at": "2026-10-19T12:13:27", "enriched_at": "2026-10-19T12:14:32"},
        ])
        invest_parent = subcategory_profiles.upsert_parent("Investments")
        subcategory_profiles.upsert_subcategory("General Investment Account Contributions", invest_parent)
        taxonomy_edit.set_parent_role(invest_parent, "investment")
        update_classification("tx_inc", "Income", "Salary", 1.0, "test")
        update_classification("tx_invest", "Investments", "General Investment Account Contributions", None, "test")

        overview = _app()
        assert not overview.exception
        overview_df = next(df.value for df in overview.dataframe if "Investment Rate" in df.value.columns)
        overview_rate = overview_df.iloc[0]["Investment Rate"]

        over_time = _app("over_time")
        assert not over_time.exception
        over_time_df = next(df.value for df in over_time.dataframe if "Investment Rate" in df.value.columns)
        over_time_rate = over_time_df.loc[over_time_df["Month"] == "2026-10", "Investment Rate"].iloc[0]

        assert overview_rate == pytest.approx(25.0)
        assert overview_rate == pytest.approx(over_time_rate)


def test_subscription_shows_its_last_payment_and_flags_a_price_that_differs(db):
    """The last payment to each subscription's merchant is shown. A 'differs' badge marks one that is off
    the stored amount by the price alert's rule (50p and 5%). Display only: the stored amount and the
    active flag are left as they are."""
    _seed(db)
    recent = (datetime.now() - timedelta(days=3)).strftime("%Y-%m-%d 10:00:00")
    insert_transaction(database_functions.get_con(), "gym_1", amount=-18.39, merchant_name="Gym", created_at=recent)
    insert_transaction(database_functions.get_con(), "apple_1", amount=-0.99, merchant_name="Apple", created_at=recent)
    subscriptions.upsert_subscription("Gym", 22.0, "monthly", "Gym")
    subscriptions.upsert_subscription("Apple", 0.99, "monthly", "Apple")
    subscriptions.upsert_subscription("Monzo Perks", 7.0, "monthly")
    subscriptions.upsert_subscription("OpenAI", 7.0, "monthly", "OpenAI")

    at = _app("subscriptions")
    assert not at.exception
    lines = [md.value for md in at.markdown]
    gym = next(v for v in lines if "last paid" in v and "18.39" in v)
    apple = next(v for v in lines if "last paid" in v and "0.99" in v)
    assert "differs" in gym
    assert "differs" not in apple
    # Monzo Perks and OpenAI have no payment seen: each shows "no payments found", and no badge.
    assert sum("no payments found" in v for v in lines) == 2

    stored = {s["name"]: s for s in subscriptions.get_subscriptions()}
    assert float(stored["Gym"]["amount"]) == pytest.approx(22.0)
    assert stored["Gym"]["active"] is True

    # Setting the stored amount to the price paid clears the badge on the next page load.
    subscriptions.update_subscription(stored["Gym"]["id"], "Gym", 18.39, "monthly", "Gym")
    st.cache_data.clear()
    at = _app("subscriptions")
    assert not at.exception
    gym = next(md.value for md in at.markdown if "last paid" in md.value and "18.39" in md.value)
    assert "differs" not in gym


def _seed_payment_on(txn_id: str, when: datetime):
    stamp = when.strftime("%Y-%m-%dT%H:%M:%S")
    write_to_db([{"id": txn_id, "payload": {"data": {
        "amount": -1500, "currency": "GBP", "description": "Lunch",
        "category": "eating_out", "merchant": {"name": "Pret"},
        "counterparty": {"name": ""}, "is_load": False,
        "created": stamp + "Z", "settled": stamp + "Z",
    }}, "user_context": "lunch", "skipped": False,
     "received_at": stamp, "enriched_at": stamp}])
    update_classification(txn_id, "Food", "Eating Out", 1.0, "test")


def test_current_month_is_labelled_so_far_when_the_range_ends_today(db):
    """DONE test for UI plan item 1: a range ending today labels the current month
    "so far" in Over Time's Monthly Totals and Overview's Monthly breakdown, and the
    Averages caption says it is counted."""
    database_functions._seed_taxonomy()
    now = datetime.now().replace(microsecond=0)
    this_month = now.strftime("%Y-%m")
    _seed_payment_on("tx_today", now)
    over_time = _app("over_time")
    frame = next(d for d in over_time.dataframe if "Saved %" in d.value.columns)
    assert f"{this_month} (so far)" in list(frame.value["Month"])
    assert any("(so far)" in c.value and "not finished" in c.value for c in over_time.caption)
    overview = _app()
    frame = next(d for d in overview.dataframe if "Saved %" in d.value.columns)
    assert f"{this_month} (so far)" in list(frame.value["Month"])


def test_no_so_far_label_when_the_range_ends_in_a_past_month(db):
    """A range that ends at a past month shows no "so far" label anywhere."""
    _seed(db)  # one payment on 2026-01-15, so "All time" ends then
    over_time = _app("over_time")
    frame = next(d for d in over_time.dataframe if "Saved %" in d.value.columns)
    assert not any("so far" in m for m in frame.value["Month"])
    assert not any("so far" in c.value for c in over_time.caption)
    overview = _app()
    frame = next(d for d in overview.dataframe if "Saved %" in d.value.columns)
    assert not any("so far" in m for m in frame.value["Month"])


def test_budget_page_names_all_spend_including_unclassified_spend(db):
    """The Budget page's all-spend line is the Overview's Spend for the month, unclassified payments included."""
    database_functions._seed_taxonomy()
    month = datetime.now().replace(day=1, hour=12, minute=0, second=0, microsecond=0)
    when = month.strftime("%Y-%m-%d %H:%M:%S")
    insert_transaction(db, "bg_classified", amount=-40, created_at=when, merchant_name="Tesco",
                       llm_category="Food & Drink", llm_subcategory="Groceries")
    insert_transaction(db, "bg_unclassified", amount=-7, created_at=when, merchant_name="Corner Shop")
    at = _app("budget")
    assert not at.exception
    captions = [c.value for c in at.caption]
    assert any(c.startswith(f"All spend in {month:%B}: £47.00") and "of which unclassified £7.00" in c
               and "£47.00 of it is outside" in c
               and "same as the Overview's Spend" in c for c in captions), captions

def test_over_time_chart_x_labels_mark_the_current_month_so_far(db):
    """DONE test for UI plan item 1: with a range that includes the current month, every Over Time
    chart that shows it labels it "(so far)" on x, never the bare year-month; past months stay plain."""
    database_functions._seed_taxonomy()
    now = datetime.now().replace(microsecond=0)
    this_month = now.strftime("%Y-%m")
    last = (now.replace(day=1) - timedelta(days=1)).replace(day=1, hour=10)
    for tx_id, when, amount, category in [
        ("tx_last_pay", last, 200000, "Salary"), ("tx_last_shop", last, -6000, "Groceries"),
        ("tx_now_pay", now, 200000, "Salary"), ("tx_now_shop", now, -3000, "Groceries"),
    ]:
        stamp = when.strftime("%Y-%m-%dT%H:%M:%S")
        write_to_db([{"id": tx_id, "payload": {"data": {
            "amount": amount, "currency": "GBP", "description": category,
            "category": "salary" if category == "Salary" else "groceries",
            "merchant": {"name": "Tesco"}, "counterparty": {"name": ""}, "is_load": False,
            "created": stamp + "Z", "settled": stamp + "Z"}},
            "user_context": category.lower(), "skipped": False,
            "received_at": stamp, "enriched_at": stamp}])
        if category == "Salary":
            update_classification(tx_id, "Income", "Salary", 1.0, "test")
        else:
            update_classification(tx_id, "Food & Drink", "Groceries", 1.0, "test")
    over_time = _app("over_time")
    assert not over_time.exception
    specs = [str(el.proto.spec) for el in over_time.get("plotly_chart")]
    showing = [s for s in specs if this_month in s]
    # Every chart that plots the current month carries the labelled form and not the bare one.
    for spec in showing:
        assert f"{this_month} (so far)" in spec
        assert f"'{this_month}'" not in spec and f'"{this_month}"' not in spec
    assert len(showing) >= 3, "expected the category, subcategory and Net % charts"
    assert any("Net %" in s for s in showing)
    assert not any(f"{last.strftime('%Y-%m')} (so far)" in s for s in specs)


def test_over_time_invested_and_saved_bar_charts_mark_the_current_month_so_far(db):
    """The Invested and Saved bar charts (_net_flow_chart) need money put into an investment and a
    saving category in two months to draw at all, so the test above never reaches them. Seed that, and
    check both render and label the current month "(so far)" on x, never the bare year-month."""
    database_functions._seed_taxonomy()
    invest_parent = subcategory_profiles.upsert_parent("Investments")
    subcategory_profiles.upsert_subcategory("General Investment Account Contributions", invest_parent)
    taxonomy_edit.set_parent_role(invest_parent, "investment")
    save_parent = subcategory_profiles.upsert_parent("Savings")
    subcategory_profiles.upsert_subcategory("Deposit", save_parent)
    taxonomy_edit.set_parent_role(save_parent, "saving")
    now = datetime.now().replace(microsecond=0)
    this_month = now.strftime("%Y-%m")
    last = (now.replace(day=1) - timedelta(days=1)).replace(day=1, hour=10)
    for tx_id, when, parent, sub in [
        ("tx_inv_last", last, "Investments", "General Investment Account Contributions"),
        ("tx_inv_now", now, "Investments", "General Investment Account Contributions"),
        ("tx_sav_last", last, "Savings", "Deposit"),
        ("tx_sav_now", now, "Savings", "Deposit"),
    ]:
        stamp = when.strftime("%Y-%m-%dT%H:%M:%S")
        write_to_db([{"id": tx_id, "payload": {"data": {
            "amount": -10000, "currency": "GBP", "description": sub, "category": "general",
            "merchant": None, "counterparty": {}, "is_load": False,
            "created": stamp + "Z", "settled": stamp + "Z"}},
            "user_context": sub, "skipped": False,
            "received_at": stamp, "enriched_at": stamp}])
        update_classification(tx_id, parent, sub, None, "test")
    over_time = _app("over_time")
    assert not over_time.exception
    specs = [str(el.proto.spec) for el in over_time.get("plotly_chart")]
    for title in ("Invested each month", "Saved each month"):
        bars = [s for s in specs if title in s]
        assert len(bars) == 1, f"the {title!r} bar chart did not render"
        assert f"{this_month} (so far)" in bars[0]
        assert f"'{this_month}'" not in bars[0] and f'"{this_month}"' not in bars[0]
        assert f"{last.strftime('%Y-%m')} (so far)" not in bars[0]


def test_over_time_chart_x_labels_have_no_so_far_for_a_past_range(db):
    _seed(db)  # one payment on 2026-01-15, so "All time" ends then
    over_time = _app("over_time")
    assert not over_time.exception
    assert not any("so far" in str(el.proto.spec) for el in over_time.get("plotly_chart"))
