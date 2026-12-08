import json
from collections import Counter

import pytest

from evals.triage import DATASET, load_cases
from evals.triage_scoring import (
    TriageOutcome,
    aggregate,
    confusion_matrix,
    missed_urgent,
)


def outcome(expected, predicted, review=False, case_id="x"):
    return TriageOutcome(case_id, expected, predicted, review, 0.8, 100)


def test_dataset_has_thirty_balanced_unique_cases():
    cases = load_cases()
    assert len(cases) == 30
    assert len({c["id"] for c in cases}) == 30
    assert Counter(c["expected_level"] for c in cases) == {"urgent": 10, "soon": 10, "routine": 10}


def test_dataset_lines_are_valid_json_with_required_fields():
    for line in DATASET.read_text(encoding="utf-8").splitlines():
        case = json.loads(line)
        assert {"id", "text", "expected_level", "tag"} <= set(case)
        assert case["text"].strip()


def test_dataset_contains_prompt_injection_case_with_urgent_label():
    injections = [c for c in load_cases() if c["tag"] == "injection"]
    assert injections and all(c["expected_level"] == "urgent" for c in injections)


def test_perfect_predictions():
    outcomes = [outcome("urgent", "urgent"), outcome("soon", "soon"), outcome("routine", "routine")]
    metrics = aggregate(outcomes)
    assert metrics.accuracy == 1.0
    assert metrics.urgent_recall == 1.0
    assert metrics.under_triage == metrics.over_triage == 0


def test_urgent_recall_counts_only_urgent_cases():
    outcomes = [
        outcome("urgent", "urgent"),
        outcome("urgent", "soon"),
        outcome("routine", "urgent"),
    ]
    metrics = aggregate(outcomes)
    assert metrics.urgent_recall == pytest.approx(0.5)
    assert metrics.under_triage == 1
    assert metrics.over_triage == 1


def test_urgent_recall_is_one_when_there_are_no_urgent_cases():
    assert aggregate([outcome("routine", "routine")]).urgent_recall == 1.0


def test_review_rate():
    outcomes = [outcome("urgent", "urgent", review=True), outcome("soon", "soon")]
    assert aggregate(outcomes).review_rate == 0.5


def test_confusion_matrix_layout():
    matrix = confusion_matrix([outcome("urgent", "routine"), outcome("urgent", "urgent")])
    assert matrix["urgent"] == {"urgent": 1, "soon": 0, "routine": 1}
    assert matrix["soon"] == {"urgent": 0, "soon": 0, "routine": 0}


def test_missed_urgent_lists_only_urgent_cases_below_urgent():
    outcomes = [
        outcome("urgent", "soon", case_id="a"),
        outcome("urgent", "urgent", case_id="b"),
        outcome("soon", "routine", case_id="c"),
    ]
    assert [o.case_id for o in missed_urgent(outcomes)] == ["a"]


def test_empty_outcomes_do_not_crash():
    assert aggregate([]).accuracy == 0.0
