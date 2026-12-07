from pathlib import Path

import pandas as pd
import pytest

from dashboard_helpers import (
    FREQ_MONTHLY, ROLE_METRICS, pct_delta, detect_subscriptions, should_deactivate_subscription,
    sanitize_classification_edit, role_breakdown, merchant_display_name,
    backup_label, backup_reason, backup_coverage, format_bytes, latest_payment,
    backup_label, backup_reason, backup_coverage, format_bytes, refresh_due,
    money_in_and_out, actual_totals, summary_period_bounds, summary_check,
)


def _txn_df(rows: list[dict]) -> pd.DataFrame:
    """Build a minimal transactions-shaped DataFrame from partial row dicts."""
    defaults = {"merchant_name": None, "amount": 0.0, "skipped": False}
    df = pd.DataFrame([{**defaults, **r} for r in rows])
    df["created_at"] = pd.to_datetime(df["created_at"])
    return df


def _dates(start: str, count: int, step_days: int) -> list[str]:
    base = pd.Timestamp(start)
    return [(base + pd.Timedelta(days=step_days * i)).strftime("%Y-%m-%d") for i in range(count)]


class TestRefreshDue:
    def test_not_due_while_the_read_is_young(self):
        assert refresh_due(loaded_at=1000.0, now=1044.9) is False

    def test_due_once_the_read_is_45_seconds_old(self):
        assert refresh_due(loaded_at=1000.0, now=1045.0) is True

    def test_a_read_past_its_ttl_is_due(self):
        assert refresh_due(loaded_at=1000.0, now=1090.0) is True


class TestPctDelta:
    def test_zero_previous_returns_none(self):
        assert pct_delta(100, 0) is None

    def test_positive_delta(self):
        assert pct_delta(110, 100) == 10.0

    def test_negative_delta(self):
        assert pct_delta(90, 100) == -10.0

    def test_rounds_to_one_decimal(self):
        assert pct_delta(100, 97) == pytest.approx(3.1)


class TestMerchantDisplayName:
    def test_prefers_merchant_name(self):
        df = pd.DataFrame({"merchant_name": ["Tesco"], "counterparty_name": ["TESCO PLC"]})
        assert merchant_display_name(df).tolist() == ["Tesco"]

    def test_falls_back_to_counterparty_when_merchant_null(self):
        df = pd.DataFrame({"merchant_name": [None], "counterparty_name": ["Landlord"]})
        assert merchant_display_name(df).tolist() == ["Landlord"]

    def test_falls_back_to_counterparty_when_merchant_empty_string(self):
        """Monzo sends merchant_name='' (not NULL) for many direct debits and
        bank transfers -- fillna() alone leaves the empty string in place, which
        silently drops those rows out of every merchant-based grouping."""
        df = pd.DataFrame({"merchant_name": [""], "counterparty_name": ["Landlord"]})
        assert merchant_display_name(df).tolist() == ["Landlord"]

    def test_null_when_neither_is_present(self):
        df = pd.DataFrame({"merchant_name": [""], "counterparty_name": [None]})
        assert merchant_display_name(df).isna().tolist() == [True]

    def test_works_without_counterparty_column(self):
        """Some callers pass a slimmed-down frame with no counterparty_name."""
        df = pd.DataFrame({"merchant_name": ["Tesco", ""]})
        result = merchant_display_name(df)
        assert result.tolist()[0] == "Tesco"
        assert pd.isna(result.tolist()[1])

    def test_empty_frame_does_not_raise(self):
        df = pd.DataFrame({"merchant_name": [], "counterparty_name": []})
        assert merchant_display_name(df).tolist() == []


class TestDetectSubscriptions:
    def test_detects_monthly_cadence(self):
        df = _txn_df([
            {"created_at": d, "merchant_name": "Netflix", "amount": -9.99}
            for d in _dates("2026-01-01", 4, 30)
        ])
        candidates = detect_subscriptions(df, confirmed_names=set(), reference_date=pd.Timestamp("2026-04-05"))
        assert len(candidates) == 1
        assert candidates[0]["name"] == "Netflix"
        assert candidates[0]["frequency"] == "monthly"
        assert candidates[0]["amount"] == 9.99

    def test_detects_weekly_cadence(self):
        df = _txn_df([
            {"created_at": d, "merchant_name": "Meal Kit Co", "amount": -25.00}
            for d in _dates("2026-01-01", 5, 7)
        ])
        candidates = detect_subscriptions(df, confirmed_names=set(), reference_date=pd.Timestamp("2026-02-01"))
        assert len(candidates) == 1
        assert candidates[0]["frequency"] == "weekly"

    def test_few_occurrences_not_enough_for_fast_cadence(self):
        """Regression test: two occurrences spaced ~7 days apart (one gap) is
        weak evidence of a real weekly habit -- it's just as consistent with
        two coincidental one-off visits to a shop. Faster cadences (weekly/
        fortnightly) now require more supporting occurrences before being
        suggested (the exact real-world case that triggered this: a
        physical shop visited 3 times in quick succession, never again, got
        suggested as a "weekly subscription")."""
        df = _txn_df([
            {"created_at": d, "merchant_name": "B&M", "amount": -5.00}
            for d in _dates("2026-01-01", 3, 7)
        ])
        candidates = detect_subscriptions(df, confirmed_names=set(), reference_date=pd.Timestamp("2026-01-16"))
        assert candidates == []

    def test_stale_pattern_not_suggested(self):
        """Regression test: a cadence-matching pattern whose last occurrence
        is long past its expected interval is a lapsed one-off, not a
        currently-active subscription worth suggesting -- e.g. weekly-spaced
        visits to a shop the user "hasn't been to in ages" shouldn't still
        show up as a suggested subscription months later."""
        df = _txn_df([
            {"created_at": d, "merchant_name": "B&M", "amount": -5.00}
            for d in _dates("2026-01-01", 4, 7)
        ])
        # Enough occurrences to pass the count bar, but reference_date is
        # months after the last transaction -- well outside weekly's window.
        candidates = detect_subscriptions(df, confirmed_names=set(), reference_date=pd.Timestamp("2026-06-01"))
        assert candidates == []

    def test_irregular_spend_not_detected(self):
        # Highly variable gaps (2, 40, 5, 60 days) — not subscription-like
        df = _txn_df([
            {"created_at": d, "merchant_name": "Corner Shop", "amount": -4.50}
            for d in ["2026-01-01", "2026-01-03", "2026-02-12", "2026-02-17", "2026-04-18"]
        ])
        candidates = detect_subscriptions(df, confirmed_names=set())
        assert candidates == []

    def test_already_confirmed_merchant_excluded(self):
        df = _txn_df([
            {"created_at": d, "merchant_name": "Netflix", "amount": -9.99}
            for d in _dates("2026-01-01", 4, 30)
        ])
        candidates = detect_subscriptions(df, confirmed_names={"Netflix"})
        assert candidates == []

    def test_single_occurrence_excluded(self):
        df = _txn_df([{"created_at": "2026-01-01", "merchant_name": "Netflix", "amount": -9.99}])
        candidates = detect_subscriptions(df, confirmed_names=set())
        assert candidates == []

    def test_skipped_transactions_excluded(self):
        df = _txn_df([
            {"created_at": d, "merchant_name": "Netflix", "amount": -9.99, "skipped": True}
            for d in _dates("2026-01-01", 4, 30)
        ])
        candidates = detect_subscriptions(df, confirmed_names=set())
        assert candidates == []

    def test_detects_via_counterparty_name_when_merchant_name_missing(self):
        """Regression test: many direct debits/bank transfers never populate
        merchant_name at all, reporting counterparty_name instead -- a
        subscription paid that way used to be invisible to detection
        entirely, since the old filter required merchant_name.notna()."""
        df = _txn_df([
            {"created_at": d, "merchant_name": None, "counterparty_name": "NETFLIX.COM", "amount": -9.99}
            for d in _dates("2026-01-01", 4, 30)
        ])
        candidates = detect_subscriptions(df, confirmed_names=set(), reference_date=pd.Timestamp("2026-04-05"))
        assert len(candidates) == 1
        assert candidates[0]["name"] == "NETFLIX.COM"
        assert candidates[0]["frequency"] == "monthly"

    def test_income_not_treated_as_subscription(self):
        df = _txn_df([
            {"created_at": d, "merchant_name": "Employer", "amount": 2000.0}
            for d in _dates("2026-01-01", 4, 30)
        ])
        candidates = detect_subscriptions(df, confirmed_names=set())
        assert candidates == []

    def test_monthly_cost_uses_freq_monthly_table(self):
        df = _txn_df([
            {"created_at": d, "merchant_name": "Annual Mag", "amount": -60.0}
            for d in _dates("2024-01-01", 3, 365)
        ])
        candidates = detect_subscriptions(df, confirmed_names=set(), reference_date=pd.Timestamp("2026-01-10"))
        assert len(candidates) == 1
        assert candidates[0]["monthly_cost"] == pytest.approx(60.0 * FREQ_MONTHLY["annual"])


class TestShouldDeactivateSubscription:
    def test_recent_transaction_keeps_active(self):
        df = _txn_df([{"created_at": "2026-06-20", "merchant_name": "Netflix", "amount": -9.99}])
        cutoff = pd.Timestamp("2026-06-01")
        sub = {"merchant_name": "Netflix", "name": "Netflix"}
        assert should_deactivate_subscription(sub, df, cutoff) is False

    def test_only_old_transactions_deactivates(self):
        df = _txn_df([{"created_at": "2026-01-01", "merchant_name": "Netflix", "amount": -9.99}])
        cutoff = pd.Timestamp("2026-06-01")
        sub = {"merchant_name": "Netflix", "name": "Netflix"}
        assert should_deactivate_subscription(sub, df, cutoff) is True

    def test_no_matching_transactions_deactivates(self):
        df = _txn_df([{"created_at": "2026-06-20", "merchant_name": "Spotify", "amount": -9.99}])
        cutoff = pd.Timestamp("2026-06-01")
        sub = {"merchant_name": "Netflix", "name": "Netflix"}
        assert should_deactivate_subscription(sub, df, cutoff) is True

    def test_falls_back_to_name_when_no_merchant_name(self):
        df = _txn_df([{"created_at": "2026-06-20", "merchant_name": "Netflix Inc", "amount": -9.99}])
        cutoff = pd.Timestamp("2026-06-01")
        sub = {"merchant_name": None, "name": "Netflix"}
        assert should_deactivate_subscription(sub, df, cutoff) is False

    def test_regex_special_characters_do_not_crash(self):
        """Regression test: merchant names with regex-special characters (e.g. an
        unbalanced parenthesis) used to crash with ArrowInvalid before this was
        fixed to use a literal substring match instead of a regex."""
        df = _txn_df([{"created_at": "2026-06-20", "merchant_name": "EE (UK) Mobile", "amount": -20.0}])
        cutoff = pd.Timestamp("2026-06-01")
        sub = {"merchant_name": "EE (UK", "name": "EE (UK"}
        assert should_deactivate_subscription(sub, df, cutoff) is False

    def test_regex_special_characters_do_not_false_match(self):
        """'3.99' must not match '3x99' — '.' is not a wildcard here."""
        df = _txn_df([{"created_at": "2026-06-20", "merchant_name": "3x99 Deals", "amount": -5.0}])
        cutoff = pd.Timestamp("2026-06-01")
        sub = {"merchant_name": "3.99", "name": "3.99"}
        assert should_deactivate_subscription(sub, df, cutoff) is True

    def test_recent_transaction_via_counterparty_name_keeps_active(self):
        """Regression test: a subscription paid by direct debit may only ever
        show up via counterparty_name (merchant_name null) -- matching
        against merchant_name alone used to make this look like it had no
        recent transaction at all, silently auto-deactivating a subscription
        that's actually still active."""
        df = _txn_df([{
            "created_at": "2026-06-20", "merchant_name": None,
            "counterparty_name": "NETFLIX.COM", "amount": -9.99,
        }])
        cutoff = pd.Timestamp("2026-06-01")
        sub = {"merchant_name": "NETFLIX.COM", "name": "Netflix"}
        assert should_deactivate_subscription(sub, df, cutoff) is False


class TestSavingIsItsOwnRole:
    """'saving' is mechanically identical to 'investment' (role_breakdown
    doesn't care which role name it's given) but must never be the SAME role
    -- a real investment contribution and a savings-pot deposit have to stay
    numerically separate, not combined under one figure."""

    def test_saved_role_metric_maps_to_the_saving_role_only(self):
        assert ROLE_METRICS["Saved"] == ("saving",)

    def test_investment_and_saving_are_distinct_roles(self):
        assert "investment" not in ROLE_METRICS["Saved"]
        assert "saving" not in ROLE_METRICS["Invested"]

    def test_an_investment_and_a_saving_transaction_do_not_sum_together(self):
        df = _role_df([
            {"role": "investment", "amount": -250.0, "llm_category": "Investments"},
            {"role": "saving", "amount": -500.0, "llm_category": "Savings"},
        ])
        invested = role_breakdown(df, ROLE_METRICS["Invested"], "llm_category", sign="negative")
        saved = role_breakdown(df, ROLE_METRICS["Saved"], "llm_category", sign="negative")
        assert invested["Amount"].sum() == 250.0
        assert saved["Amount"].sum() == 500.0


def _role_df(rows: list[dict]) -> pd.DataFrame:
    defaults = {"llm_category": None, "llm_subcategory": None, "month": None}
    return pd.DataFrame([{**defaults, **r} for r in rows])


class TestRoleBreakdown:
    def test_filters_by_role(self):
        df = _role_df([
            {"role": "spend", "amount": -10.0, "llm_category": "Food & Drink"},
            {"role": "income", "amount": 100.0, "llm_category": "Income"},
        ])
        result = role_breakdown(df, ("spend",), "llm_category")
        assert list(result["Category"]) == ["Food & Drink"]
        assert result["Amount"].iloc[0] == 10.0

    def test_multiple_roles(self):
        df = _role_df([
            {"role": "transfer", "amount": 20.0, "llm_category": "Transfers"},
            {"role": "excluded", "amount": 5.0, "llm_category": "Income"},
            {"role": "spend", "amount": -10.0, "llm_category": "Food & Drink"},
        ])
        result = role_breakdown(df, ("transfer", "excluded"), "llm_category")
        assert set(result["Category"]) == {"Transfers", "Income"}

    def test_sign_negative_excludes_positive_rows(self):
        """Regression test: a bidirectional role like "transfer" can have both
        an Inbound (positive) and Outbound (negative) subcategory. Without
        restricting to one sign, an "Outgoings" chart would show an Inbound
        Transfer bar alongside Outbound -- money coming in, mislabeled as
        something going out."""
        df = _role_df([
            {"role": "transfer", "amount": -674.0, "llm_category": "Transfers", "llm_subcategory": "Outbound Transfer"},
            {"role": "transfer", "amount": 540.0, "llm_category": "Transfers", "llm_subcategory": "Inbound Transfer"},
        ])
        result = role_breakdown(df, ("transfer",), "llm_subcategory", sign="negative")
        assert list(result["Subcategory"]) == ["Outbound Transfer"]
        assert result["Amount"].iloc[0] == 674.0

    def test_sign_positive_excludes_negative_rows(self):
        df = _role_df([
            {"role": "transfer", "amount": -674.0, "llm_category": "Transfers", "llm_subcategory": "Outbound Transfer"},
            {"role": "transfer", "amount": 540.0, "llm_category": "Transfers", "llm_subcategory": "Inbound Transfer"},
        ])
        result = role_breakdown(df, ("transfer",), "llm_subcategory", sign="positive")
        assert list(result["Subcategory"]) == ["Inbound Transfer"]
        assert result["Amount"].iloc[0] == 540.0

    def test_sums_and_sorts_descending_by_amount(self):
        df = _role_df([
            {"role": "spend", "amount": -5.0, "llm_category": "Small"},
            {"role": "spend", "amount": -50.0, "llm_category": "Big"},
            {"role": "spend", "amount": -3.0, "llm_category": "Small"},
        ])
        result = role_breakdown(df, ("spend",), "llm_category")
        assert list(result["Category"]) == ["Big", "Small"]
        assert result.loc[result["Category"] == "Small", "Amount"].iloc[0] == 8.0

    def test_missing_category_becomes_unclassified(self):
        df = _role_df([{"role": "spend", "amount": -10.0, "llm_category": None}])
        result = role_breakdown(df, ("spend",), "llm_category")
        assert list(result["Category"]) == ["Unclassified"]

    def test_empty_input_returns_empty_frame_with_expected_columns(self):
        df = _role_df([{"role": "income", "amount": 100.0, "llm_category": "Income"}])
        result = role_breakdown(df, ("spend",), "llm_category")
        assert result.empty
        assert list(result.columns) == ["Category", "Amount"]

    def test_subcategory_grouping_uses_subcategory_label(self):
        df = _role_df([
            {"role": "spend", "amount": -10.0, "llm_category": "Food & Drink", "llm_subcategory": "Groceries"},
        ])
        result = role_breakdown(df, ("spend",), "llm_subcategory")
        assert list(result.columns) == ["Subcategory", "Amount"]
        assert list(result["Subcategory"]) == ["Groceries"]

    def test_by_month_groups_by_month_and_keeps_month_order(self):
        df = _role_df([
            {"role": "spend", "amount": -10.0, "llm_category": "Food & Drink", "month": "2026-02"},
            {"role": "spend", "amount": -20.0, "llm_category": "Food & Drink", "month": "2026-01"},
        ])
        result = role_breakdown(df, ("spend",), "llm_category", by_month=True)
        assert list(result.columns) == ["Month", "Category", "Amount"]
        assert list(result["Month"]) == ["2026-01", "2026-02"], "month grouping should not be amount-sorted"


class TestSanitizeClassificationEdit:
    def test_passes_through_valid_category_and_subcategory(self):
        assert sanitize_classification_edit("Food & Drink", "Groceries") == ("Food & Drink", "Groceries")

    def test_empty_subcategory_becomes_none(self):
        assert sanitize_classification_edit("Food & Drink", "") == ("Food & Drink", None)

    def test_clearing_category_also_clears_subcategory(self):
        """Regression test: a subcategory can't exist without a parent — saving
        one without the other used to create an orphaned label invisible to
        every category-based view."""
        assert sanitize_classification_edit("", "Groceries") == (None, None)

    def test_clearing_category_with_none_subcategory(self):
        assert sanitize_classification_edit(None, None) == (None, None)

    def test_both_empty_stays_empty(self):
        assert sanitize_classification_edit("", "") == (None, None)

    def test_a_blanked_category_arriving_as_nan_is_treated_as_empty(self):
        """Regression test: a blanked SelectboxColumn cell round-trips through
        st.data_editor as float NaN, not "" or None. `not nan` is False in
        Python (NaN is truthy), so a plain falsiness check let it through to
        upsert_parent(nan) -- which DuckDB rejected trying to compare a
        float-typed parameter against the VARCHAR category name column,
        crashing the "clear this transaction's label" save entirely."""
        assert sanitize_classification_edit(float("nan"), float("nan")) == (None, None)

    def test_a_blanked_subcategory_arriving_as_nan_is_treated_as_empty(self):
        assert sanitize_classification_edit("Food & Drink", float("nan")) == ("Food & Drink", None)


class TestBackupNameFormatting:
    def test_label_is_a_readable_timestamp(self):
        assert backup_label(Path("/b/20260813-214233_manual")) == "2026-08-13 21:42"

    def test_label_falls_back_to_the_folder_name_when_unparseable(self):
        """A hand-made or renamed folder in backups/ should still be listed
        rather than taking down the Settings tab."""
        assert backup_label(Path("/b/my-own-copy")) == "my-own-copy"

    def test_reason_is_extracted(self):
        assert backup_reason(Path("/b/20260813-214233_wipe-taxonomy")) == "wipe-taxonomy"

    def test_reason_keeps_underscores_from_the_category_name(self):
        """Only the first underscore separates stamp from reason -- a category
        name may contain its own."""
        assert backup_reason(Path("/b/20260813-214233_delete-parent-Bills_Utils")) == \
            "delete-parent-Bills_Utils"

    def test_same_second_collision_suffix_is_hidden(self):
        assert backup_reason(Path("/b/20260813-214233_wipe-labels-2")) == "wipe-labels"

    def test_trailing_digits_that_are_part_of_the_name_are_kept(self):
        assert backup_reason(Path("/b/20260813-214233_manual")) == "manual"

    def test_missing_reason_shows_a_dash(self):
        assert backup_reason(Path("/b/20260813-214233")) == "—"


class TestFormatBytes:
    def test_bytes_have_no_decimal(self):
        assert format_bytes(512) == "512 B"

    def test_scales_to_kilobytes(self):
        assert format_bytes(2048) == "2.0 KB"

    def test_scales_to_megabytes(self):
        assert format_bytes(5 * 1024 * 1024) == "5.0 MB"

    def test_scales_to_gigabytes(self):
        assert format_bytes(3 * 1024 ** 3) == "3.0 GB"

    def test_zero_and_none_show_a_dash(self):
        assert format_bytes(0) == "—"
        assert format_bytes(None) == "—"


class TestBackupCoverage:
    def test_renders_a_range(self):
        assert backup_coverage({"earliest": "2025-01-01", "latest": "2026-08-13"}) == \
            "2025-01-01 → 2026-08-13"

    def test_single_day_is_not_shown_as_a_range(self):
        assert backup_coverage({"earliest": "2026-08-13", "latest": "2026-08-13"}) == "2026-08-13"

    def test_empty_manifest_shows_a_dash(self):
        """A backup taken before manifests existed still has to render."""
        assert backup_coverage({}) == "—"

    def test_backup_of_an_empty_database_shows_a_dash(self):
        assert backup_coverage({"earliest": None, "latest": None}) == "—"


def test_latest_payment_matches_the_payee_as_the_price_alert_does():
    """The newest money-out payment to the subscription's payee: the merchant name, else the counterparty.
    Skipped payments and money in are left out."""
    df = _txn_df([
        {"created_at": "2026-10-01", "amount": -22.0, "merchant_name": "Gym", "counterparty_name": None},
        {"created_at": "2026-11-10", "amount": -18.39, "merchant_name": "Gym", "counterparty_name": None},
        {"created_at": "2026-11-15", "amount": -9.99, "merchant_name": None, "counterparty_name": "Gym"},
        {"created_at": "2026-11-20", "amount": -5.0, "merchant_name": "Gym", "counterparty_name": None,
         "skipped": True},
        {"created_at": "2026-11-25", "amount": 30.0, "merchant_name": "Gym", "counterparty_name": None},
    ])
    paid, when = latest_payment(df, {"name": "Gym", "merchant_name": "Gym"})
    assert paid == pytest.approx(9.99)
    assert when == pd.Timestamp("2026-11-15")
    # With no merchant name stored, the subscription's own name is what the payee must equal.
    assert latest_payment(df, {"name": "Gym", "merchant_name": None})[0] == pytest.approx(9.99)
    assert latest_payment(df, {"name": "Netflix", "merchant_name": None}) is None
class TestAllMoneyInAndOutAndActual:
    """One helper for the all-money figures, and one for the Actual figures that the summary check also reads."""

    def _rows(self):
        return _txn_df([
            {"amount": 2000.0, "role": "income", "created_at": "2026-10-01"},
            {"amount": 50.0, "role": "excluded", "created_at": "2026-10-02"},        # a refund: money in, not Actual income
            {"amount": -300.0, "role": "spend", "created_at": "2026-10-03"},
            {"amount": -250.0, "role": "investment", "created_at": "2026-10-04"},
            {"amount": -500.0, "role": "saving", "created_at": "2026-10-05"},
            {"amount": -120.0, "role": "transfer", "created_at": "2026-10-06"},
        ])

    def test_money_in_and_out_counts_every_sign_whatever_the_role(self):
        out = money_in_and_out(self._rows())
        assert out["money_in"] == 2050.0
        assert out["money_out"] == 1170.0
        assert out["net"] == 880.0
        assert out["savings_rate"] == pytest.approx(880.0 / 2050.0 * 100)

    def test_actual_counts_by_role(self):
        out = actual_totals(self._rows())
        assert out["income"] == 2000.0
        assert out["spend"] == 300.0
        assert out["net"] == 1700.0
        assert out["invested"] == 250.0
        assert out["saved"] == 500.0
        assert out["excluded"] == 120.0
        assert out["excluded_in"] == 50.0

    def test_savings_rate_is_none_without_income(self):
        assert money_in_and_out(_txn_df([{"amount": -5.0, "role": "spend", "created_at": "2026-10-01"}]))[
            "savings_rate"] is None
        assert actual_totals(_txn_df([{"amount": -5.0, "role": "spend", "created_at": "2026-10-01"}]))[
            "savings_rate"] is None

    def test_summary_period_bounds_for_months_and_weeks(self):
        assert summary_period_bounds("month", "2026-02") == (pd.Timestamp("2026-02-01").date(),
                                                             pd.Timestamp("2026-02-28").date())
        assert summary_period_bounds("week", "2026-W43") == (pd.Timestamp("2026-10-19").date(),
                                                             pd.Timestamp("2026-10-25").date())

    def test_summary_check_names_each_difference_and_keeps_the_sent_figure(self):
        lines = _txn_df([
            {"amount": -40.0, "role": "spend", "created_at": "2026-10-19", "skipped": False},
            {"amount": -10.0, "role": "spend", "created_at": "2026-10-20", "skipped": True},
            {"amount": 100.0, "role": "income", "created_at": "2026-10-21", "skipped": False},
        ])
        summaries = [{"period": "week", "period_key": "2026-W43", "sent_at": pd.Timestamp("2026-10-26 08:00"),
                      "total_spend": 50.0, "total_income": 100.0, "net": 50.0,
                      "total_invested": None, "total_saved": 0.0}]
        table = summary_check(summaries, lines)
        row = table.iloc[0]
        assert row["Check"] == "Differs: Spend, Net"
        assert row["Spend sent"] == 50.0 and row["Spend now"] == 40.0   # the skipped £10 is left out
        assert row["Income now"] == 100.0 and row["Income sent"] == 100.0
        assert pd.isna(row["Invested sent"])  # not recorded when it was sent: nothing to compare



# ── The sidebar's periods, month stepper and CSV (fixed dates, so a year boundary is covered) ──

from datetime import date as _date

from dashboard_helpers import clamp_date, date_presets, expand_split_rows, export_csv, step_month

_FIRST, _LAST = _date(2025, 1, 5), _date(2026, 12, 20)


def test_month_presets_are_whole_calendar_months_ending_today():
    p = date_presets(_date(2026, 12, 6), _FIRST, _LAST)
    assert p["3 months"] == (_date(2026, 10, 1), _date(2026, 12, 6))
    assert p["6 months"] == (_date(2026, 7, 1), _date(2026, 12, 6))
    assert p["12 months"] == (_date(2026, 1, 1), _date(2026, 12, 6))
    assert p["This month"] == (_date(2026, 12, 1), _date(2026, 12, 6))
    assert p["Last month"] == (_date(2026, 11, 1), _date(2026, 11, 30))


def test_month_presets_cross_the_year_boundary():
    p = date_presets(_date(2027, 1, 15), _FIRST, _LAST)
    assert p["3 months"] == (_date(2026, 11, 1), _date(2027, 1, 15))
    assert p["12 months"] == (_date(2026, 2, 1), _date(2027, 1, 15))
    assert p["Last month"] == (_date(2026, 12, 1), _date(2026, 12, 31))
    assert p["YTD"] == (_date(2027, 1, 1), _date(2027, 1, 15))


def test_clamp_date_moves_a_date_into_the_payments_on_record():
    assert clamp_date(_date(2024, 1, 1), _FIRST, _LAST) == _FIRST
    assert clamp_date(_date(2027, 1, 1), _FIRST, _LAST) == _LAST
    assert clamp_date(_date(2026, 3, 3), _FIRST, _LAST) == _date(2026, 3, 3)


def test_stepping_back_from_january_lands_on_december_of_the_year_before():
    assert step_month(_date(2026, 1, 20), -1, _FIRST, _LAST) == (_date(2025, 12, 1), _date(2025, 12, 31))


def test_stepping_on_from_december_lands_on_january():
    assert step_month(_date(2025, 12, 31), 1, _FIRST, _LAST) == (_date(2026, 1, 1), _date(2026, 1, 31))


def test_stepping_clamps_to_the_first_and_last_payment():
    assert step_month(_date(2025, 2, 10), -1, _FIRST, _LAST) == (_FIRST, _date(2025, 1, 31))
    assert step_month(_date(2026, 11, 10), 1, _FIRST, _LAST) == (_date(2026, 12, 1), _LAST)


def test_the_csv_lists_a_split_payment_by_part_not_as_one_whole_payment():
    payments = pd.DataFrame([
        {"id": "plain", "created_at": pd.Timestamp("2026-12-01 10:00"), "merchant_name": "Pret", "counterparty_name": None,
         "description": "lunch", "amount": -4.0, "llm_category": "Food & Drink", "llm_subcategory": "Groceries",
         "user_context": "", "role": "spend"},
        {"id": "split", "created_at": pd.Timestamp("2026-12-02 10:00"), "merchant_name": "Sainsbury's", "counterparty_name": None,
         "description": "shop", "amount": -8.7, "llm_category": None, "llm_subcategory": None,
         "user_context": "", "role": "spend"},
    ])
    parts = pd.DataFrame([
        {"id": "split", "line_no": 1, "amount": -5.0, "llm_category": "Food & Drink", "llm_subcategory": "Groceries", "role": "spend"},
        {"id": "split", "line_no": 2, "amount": -3.7, "llm_category": "Food & Drink", "llm_subcategory": "Coffee Shops", "role": "spend"},
    ])
    csv = export_csv(expand_split_rows(payments, parts))
    rows = [line.split(",") for line in csv.strip().splitlines()[1:]]
    assert len(rows) == 3                                            # the payment, then the two parts
    assert sorted(float(r[4]) for r in rows) == [-5.0, -4.0, -3.7]   # no -8.7 whole-payment row
    assert "Coffee Shops" in csv


def test_the_stepper_names_a_calendar_month_and_keeps_other_ranges_short():
    from dashboard_helpers import period_label
    today = _date(2026, 12, 6)
    assert period_label(_date(2026, 11, 1), _date(2026, 11, 30), today) == ("November 2026", False)
    assert period_label(_date(2026, 5, 21), _date(2026, 12, 6), today) == ("21 May – 6 Dec", False)
    assert period_label(_date(2025, 5, 21), _date(2026, 12, 6), today) == ("21 May 25 – 6 Dec 26", True)
