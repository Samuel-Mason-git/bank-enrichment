"""Sorting a split's parts into categories: the classifier's own passes are stubbed, so these check the wiring only."""
import llm_labelling as ll
import split_classify
from splits import Line


PARENTS = [{"id": 1, "name": "Shopping"}, {"id": 2, "name": "Eating out"}]
SUBS = [
    {"id": 10, "parent_id": 1, "parent_name": "Shopping", "name": "Toiletries"},
    {"id": 11, "parent_id": 1, "parent_name": "Shopping", "name": "Groceries"},
    {"id": 20, "parent_id": 2, "parent_name": "Eating out", "name": "Coffee"},
]


def _setup(monkeypatch, matched=None, parents=None, subs=None):
    monkeypatch.setattr(split_classify, "get_parents", lambda: PARENTS)
    monkeypatch.setattr(split_classify, "get_subcategories", lambda: [dict(s) for s in SUBS])
    monkeypatch.setattr(ll, "_with_stats", lambda subs_: subs_)
    calls = {"match": [], "parents": [], "subs": []}

    def fake_match(client, transactions, subcategories):
        calls["match"].append([t["id"] for t in transactions])
        return matched or {}

    def fake_parents(client, transactions, parent_list, denied=None):
        calls["parents"].append([t["id"] for t in transactions])
        return parents or {}

    def fake_subs(client, transactions, parent_name, subcategories, all_parent_names, denied=None):
        calls["subs"].append((parent_name, [t["id"] for t in transactions]))
        return subs or {}

    monkeypatch.setattr(ll, "match_existing", fake_match)
    monkeypatch.setattr(ll, "classify_parents", fake_parents)
    monkeypatch.setattr(ll, "classify_subcategories", fake_subs)
    return calls


def test_parts_matched_by_the_existing_pass_get_their_category(monkeypatch):
    calls = _setup(monkeypatch, matched={"part-0": {"category": "Shopping", "subcategory": "Toiletries"}})
    lines = [Line(None, None, 2000, "toiletries"), Line(None, None, 3000, "coffee")]
    out = split_classify.classify_parts(object(), lines, "Sainsbury's", -5000)
    assert out[0] == Line(1, 10, 2000, "toiletries")
    # the second part isn't matched, so it goes on to the parent pass
    assert calls["match"] == [["part-0", "part-1"]]
    assert calls["parents"] == [["part-1"]]


def test_a_part_the_parent_pass_places_gets_a_subcategory_from_its_group(monkeypatch):
    calls = _setup(monkeypatch, parents={"part-0": "Eating out"}, subs={"part-0": "Coffee"})
    lines = [Line(None, None, 3000, "coffee"), Line(None, None, 2000, "something else")]
    out = split_classify.classify_parts(object(), lines, None, -5000)
    assert out[0] == Line(2, 20, 3000, "coffee")
    assert calls["subs"] == [("Eating out", ["part-0"])]


def test_a_part_nothing_places_stays_unclassified(monkeypatch):
    _setup(monkeypatch)
    lines = [Line(None, None, 2000, "mystery"), Line(None, None, 3000, "also mystery")]
    out = split_classify.classify_parts(object(), lines, None, -5000)
    assert out == lines
    assert all(line.subcategory_id is None and line.parent_id is None for line in out)


def test_a_name_the_classifier_invents_is_not_accepted(monkeypatch):
    _setup(monkeypatch, parents={"part-0": "Made up"})
    lines = [Line(None, None, 2000, "x"), Line(None, None, 3000, "y")]
    out = split_classify.classify_parts(object(), lines, None, -5000)
    assert out[0].subcategory_id is None and out[0].parent_id is None


def test_parts_with_no_words_are_not_sent_to_the_classifier(monkeypatch):
    calls = _setup(monkeypatch)
    lines = [Line(None, None, 2000, "  "), Line(None, None, 3000, "")]
    out = split_classify.classify_parts(object(), lines, None, -5000)
    assert out == lines
    assert calls["match"] == [] and calls["parents"] == []


def test_a_part_already_classified_is_left_alone(monkeypatch):
    calls = _setup(monkeypatch)
    lines = [Line(1, 11, 2000, "groceries"), Line(None, None, 3000, "coffee")]
    out = split_classify.classify_parts(object(), lines, None, -5000)
    assert out[0] == lines[0]
    assert calls["match"] == [["part-1"]]


def test_money_coming_in_is_signed_positive(monkeypatch):
    calls = {}

    def fake_match(client, transactions, subcategories):
        calls["amounts"] = [t["amount"] for t in transactions]
        return {}

    _setup(monkeypatch)
    monkeypatch.setattr(ll, "match_existing", fake_match)
    split_classify.classify_parts(object(), [Line(None, None, 2000, "refund"), Line(None, None, 3000, "x")],
                                  None, 5000)
    assert calls["amounts"] == [20.0, 30.0]
