"""The one text matcher, and the field to match a payment on."""
import re

import pytest

from text_match import telling_field, text_matches


@pytest.mark.parametrize("kind, pattern, expect", [
    ("exact", "the gym ltd", True), ("exact", "gym", False), ("contains", "GYM", True),
    ("regex", "^the .* ltd$", True), ("amount_range", "1-2", False),
])
def test_each_kind_of_match_ignores_case(kind, pattern, expect):
    assert text_matches("THE GYM LTD", kind, pattern) is expect


def test_a_broken_regex_is_the_callers_to_handle():
    with pytest.raises(re.error):
        text_matches("x", "regex", "(")


def test_a_merchant_beats_a_payee_which_beats_the_description():
    assert telling_field("M", "P", "D") == ("merchant_name", "M")
    assert telling_field("", "P", "D") == ("counterparty_name", "P")
    assert telling_field(None, float("nan"), "D") == ("description", "D")
    assert telling_field(None, None, "") is None
