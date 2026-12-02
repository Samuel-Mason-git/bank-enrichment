"""Reading the JSON in a model's reply: the replies that broke the classifier, the taxonomy review and the judge."""
import json

import pytest

import llm_json
import llm_labelling
import taxonomy_review
import placement_judge
from monthly_checks import agent


def test_text_after_the_array_is_ignored():
    # The reply from 26 Nov: a valid array, then more text with a closing bracket in it.
    raw = '[{"id": "tx_1", "subcategory": "Tobacco & Nicotine"}]\n\nNote: [see above]'
    assert llm_json.first_json(raw, "[") == [{"id": "tx_1", "subcategory": "Tobacco & Nicotine"}]


def test_a_bracket_in_the_words_before_the_json_is_skipped():
    raw = 'Here [in brief] are the results: [{"severity": "warn", "title": "x"}] done'
    assert llm_json.first_json(raw, "[") == [{"severity": "warn", "title": "x"}]


def test_an_object_opener_works_the_same_way():
    assert llm_json.first_json('Verdict: {"action": "approve"} thanks {x}', "{") == {"action": "approve"}


def test_no_json_at_all_is_a_value_error():
    with pytest.raises(ValueError):
        llm_json.first_json("I could not decide.", "[")


def test_a_truncated_array_is_an_error_not_a_guess():
    with pytest.raises(ValueError):
        llm_json.first_json('[{"id": "tx_1", "subcategory": "Tobacco', "[")


@pytest.mark.parametrize("parse", [
    lambda raw: llm_labelling._extract_json(raw),
    lambda raw: taxonomy_review._extract_json(raw),
    lambda raw: agent.parse_findings(raw),
])
def test_the_array_parsers_read_the_reply_that_broke_them(parse):
    raw = '[{"id": "tx_1", "severity": "warn", "title": "t", "detail": "d"}]\n\nSee [1] and [2].'
    result = parse(raw)
    assert result is not None


def test_the_taxonomy_reviewer_reads_a_proposal_followed_by_prose():
    raw = ('[{"action": "create", "target_sub": "Breakfasts", "rationale": "r", "evidence_ids": ["a"]}]\n'
           'I need to check [the rules] before I say more.')
    assert taxonomy_review._extract_json(raw)[0]["target_sub"] == "Breakfasts"


def test_the_judge_reads_a_verdict_followed_by_prose():
    raw = '{"decision": "approve", "reason": 1}\nExtra notes: [ok]'
    assert placement_judge.parse_verdict(raw) == {"decision": "approve", "reason": 1}
