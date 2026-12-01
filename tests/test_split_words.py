"""lines_from_words: a split typed as words and amounts, the way the dashboard form and the Telegram bot both enter it."""
import pytest

import splits
from splits import Line, SplitError


def test_words_and_amounts_make_context_lines():
    lines = splits.lines_from_words([("toiletries", "20"), ("coffee", "30")], 5000)
    assert lines == [Line(None, None, 2000, "toiletries"), Line(None, None, 3000, "coffee")]


def test_a_blank_amount_takes_the_rest():
    lines = splits.lines_from_words([("toiletries", "20"), ("", ""), ("groceries", "")], 5000)
    assert [l.pence for l in lines] == [2000, 3000]
    assert lines[1].context == "groceries"


def test_blank_rows_are_skipped():
    lines = splits.lines_from_words([("", ""), ("toiletries", "20"), ("", ""), ("coffee", "30")], 5000)
    assert len(lines) == 2


def test_words_are_normalised_like_the_bot():
    lines = splits.lines_from_words([("  toiletries   and  shampoo ", "20"), ("coffee", "30")], 5000)
    assert lines[0].context == "toiletries and shampoo"


def test_an_amount_without_words_is_refused():
    with pytest.raises(SplitError, match="Say what part 1 was"):
        splits.lines_from_words([("", "20"), ("coffee", "30")], 5000)


def test_only_one_part_can_take_the_rest():
    with pytest.raises(SplitError, match="Only one part can take the rest"):
        splits.lines_from_words([("a", ""), ("b", "")], 5000)


def test_too_long_words_are_refused():
    with pytest.raises(SplitError, match="keep the words"):
        splits.lines_from_words([("x" * (splits.MAX_CONTEXT + 1), "20"), ("b", "30")], 5000)


def test_nothing_filled_in_is_refused():
    with pytest.raises(SplitError, match="Describe each part"):
        splits.lines_from_words([("", ""), ("", "")], 5000)


def test_parts_that_do_not_add_up_are_refused():
    with pytest.raises(SplitError, match="still to be given"):
        splits.lines_from_words([("a", "10"), ("b", "10")], 5000)


def test_the_rest_refused_when_nothing_is_left():
    with pytest.raises(SplitError, match="Nothing is left"):
        splits.lines_from_words([("a", "50"), ("b", "")], 5000)


def test_a_bad_amount_is_refused_with_the_amount_message():
    with pytest.raises(SplitError, match="isn't an amount"):
        splits.lines_from_words([("a", "twenty"), ("b", "")], 5000)
