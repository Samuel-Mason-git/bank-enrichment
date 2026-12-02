"""The split rules on their own: amounts typed in, and whether a set of lines is a valid split."""
import pytest

import splits
from splits import Line, SplitError


@pytest.mark.parametrize("text,pence", [("20", 2000), ("20.5", 2050), ("20.50", 2050), ("£20", 2000),
                                        ("  12.00 ", 1200), ("£ 7.25", 725), ("0.01", 1), ("20.000", 2000), ("20.", 2000)])
def test_amounts_people_type_are_read(text, pence):
    assert splits.parse_amount(text) == pence


@pytest.mark.parametrize("text", ["", "   ", "abc", "£", "0", "-5", "1,000", "12.345", "20 quid",
                                  "inf", "Infinity", "-inf", "NaN", "1e3", "1_000", "0x10"])
def test_amounts_that_are_not_amounts_are_refused(text):
    with pytest.raises(SplitError):
        splits.parse_amount(text)


def test_a_non_finite_amount_gets_the_same_message_as_any_other_non_amount():
    # regression: "inf" used to escape as a decimal error the dashboard didn't catch
    with pytest.raises(SplitError, match="isn't an amount"):
        splits.parse_amount("inf")


def test_lines_that_add_up_are_a_valid_split():
    lines = [Line(1, 10, 2000), Line(2, 20, 1000), Line(3, None, 2000)]
    splits.check(-5000, lines)                      # the sign of the payment doesn't matter
    splits.check(5000, lines)


def test_lines_short_of_the_total_say_how_much_is_left():
    with pytest.raises(SplitError, match=r"£10\.00 is still to be given"):
        splits.check(-5000, [Line(1, 10, 2000), Line(2, 20, 2000)])


def test_lines_over_the_total_say_how_much_too_much():
    with pytest.raises(SplitError, match=r"£10\.00 more"):
        splits.check(-5000, [Line(1, 10, 2000), Line(2, 20, 3000), Line(3, None, 1000)])


def test_a_single_line_is_not_a_split():
    with pytest.raises(SplitError, match="at least 2 parts"):
        splits.check(-5000, [Line(1, 10, 5000)])


def test_a_zero_or_negative_part_is_refused():
    with pytest.raises(SplitError, match="above zero"):
        splits.check(-5000, [Line(1, 10, 5000), Line(2, None, 0)])
    with pytest.raises(SplitError, match="above zero"):
        splits.check(-5000, [Line(1, 10, 6000), Line(2, None, -1000)])


def test_a_zero_payment_cant_be_split():
    with pytest.raises(SplitError, match="£0"):
        splits.check(0, [Line(1, None, 1), Line(2, None, 1)])


def test_left_over_is_the_difference_either_way():
    assert splits.left_over(-5000, [Line(1, None, 2000)]) == 3000
    assert splits.left_over(-5000, [Line(1, None, 6000)]) == -1000


def test_a_line_whose_subcategory_is_in_another_category_is_refused(db):
    from tests.local_helpers import ensure_category, insert_transaction
    from splits import Line
    food, groceries = ensure_category(db, "Food & Drink", "Groceries")
    health, _ = ensure_category(db, "Health", "Dental")
    insert_transaction(db, "mixed", amount=-50.0, description="x", created_at="2026-08-10 12:00:00")
    with pytest.raises(SplitError, match="isn't in its category"):
        splits.validate(db, "mixed", [Line(health, groceries, 2500), Line(food, None, 2500)])


def test_a_split_that_adds_up_and_belongs_is_accepted(db):
    from tests.local_helpers import ensure_category, insert_transaction
    from splits import Line
    food, groceries = ensure_category(db, "Food & Drink", "Groceries")
    _, coffee = ensure_category(db, "Food & Drink", "Coffee Shops")
    insert_transaction(db, "mixed2", amount=-50.0, description="x", created_at="2026-08-10 12:00:00")
    splits.validate(db, "mixed2", [Line(food, groceries, 4000), Line(food, coffee, 1000)])


def test_a_skipped_payment_cannot_be_split_so_its_context_cannot_unskip_it(db):
    from tests.local_helpers import insert_transaction
    insert_transaction(db, "declined", amount=-8.70, skipped=True)
    with pytest.raises(ValueError, match="skipped"):
        splits.save(db, "declined", [{"parent_id": None, "subcategory_id": None, "pence": 500, "context": "a"},
                                     {"parent_id": None, "subcategory_id": None, "pence": 370, "context": "b"}],
                    "dashboard")
    assert db.execute("SELECT count(*) FROM split_events WHERE txn_id = 'declined'").fetchone()[0] == 0


@pytest.mark.parametrize("text, pence", [(".5", 50), ("20.", 2000), ("20", 2000), ("£12.50", 1250), ("0.01", 1)])
def test_plain_amounts_are_accepted(text, pence):
    assert splits.parse_amount(text) == pence


@pytest.mark.parametrize("text", ["inf", "NaN", "1e3", "Infinity", "-", "twenty", "1,000"])
def test_anything_that_is_not_a_plain_amount_is_refused(text):
    with pytest.raises(SplitError):
        splits.parse_amount(text)
