import pytest

from evals.scoring import (
    aggregate,
    aggregate_by_tag,
    match_groups,
    name_ok,
    precision_recall_f1,
    score_case,
    species_ok,
    term_matches,
    worst_cases,
)

COUGH = ["cough", "coughing"]
APPETITE = ["loss of appetite", "not eating"]
BREATH = ["difficulty breathing", "labored breathing"]


def make_case(
    symptoms=(COUGH,), red_flags=(), name="Rex", species="dog", duration=3, tags=("en", "typical")
):
    return {
        "id": "c1",
        "tags": list(tags),
        "text": "irrelevant",
        "expected": {
            "pet_name": name,
            "species": species,
            "symptoms": list(symptoms),
            "duration_days": duration,
            "red_flags": list(red_flags),
        },
    }


def make_draft(symptoms=("cough",), red_flags=(), name="Rex", species="dog", duration=3):
    return {
        "pet_name": name,
        "species": species,
        "symptoms": list(symptoms),
        "duration_days": duration,
        "severity_hint": "unknown",
        "red_flags": list(red_flags),
    }


# ---------- прості порівняння ----------


def test_name_comparison_ignores_case_and_spaces():
    assert name_ok("Рекс", " рекс ")
    assert name_ok(None, None)
    assert not name_ok("Рекс", None)
    assert not name_ok(None, "Rex")


def test_species_accepts_aliases_and_lists():
    assert species_ok("dog", "puppy")
    assert species_ok("cat", "Kitten")
    assert species_ok(["parrot", "bird"], "bird")
    assert species_ok(None, None)
    assert not species_ok("dog", "cat")
    assert not species_ok("dog", None)
    assert not species_ok(None, "dog")


@pytest.mark.parametrize(
    ("term", "expected"),
    [
        ("cough", True),
        ("Coughing", True),
        ("dry cough", True),  # містить назву з групи
        ("cou", False),  # частина слова не рахується
        ("sneezing", False),
    ],
)
def test_term_matches_group(term, expected):
    assert term_matches(term, COUGH) is expected


def test_match_groups_counts_groups_and_terms():
    groups = [COUGH, APPETITE]
    assert match_groups(["cough", "not eating", "fever"], groups) == (2, 2)
    assert match_groups(["fever"], groups) == (0, 0)
    assert match_groups(["cough", "dry cough"], groups) == (1, 2)  # два терміни в одній групі


# ---------- precision / recall / F1 ----------


def test_perfect_prediction():
    assert precision_recall_f1(["cough", "not eating"], [COUGH, APPETITE]) == (1.0, 1.0, 1.0)


def test_missing_symptom_lowers_recall_only():
    p, r, f1 = precision_recall_f1(["cough"], [COUGH, APPETITE])
    assert (p, r) == (1.0, 0.5)
    assert f1 == pytest.approx(2 / 3)


def test_extra_symptom_lowers_precision_only():
    p, r, _ = precision_recall_f1(["cough", "fever"], [COUGH])
    assert (p, r) == (0.5, 1.0)


def test_nothing_expected_and_nothing_predicted_is_perfect():
    assert precision_recall_f1([], []) == (1.0, 1.0, 1.0)


def test_nothing_predicted_but_something_expected_is_zero():
    assert precision_recall_f1([], [COUGH]) == (0.0, 0.0, 0.0)


def test_something_predicted_but_nothing_expected_has_zero_precision():
    p, r, f1 = precision_recall_f1(["cough"], [])
    assert (p, r, f1) == (0.0, 1.0, 0.0)


# ---------- score_case ----------


def test_perfect_case():
    result = score_case(make_case(), make_draft(), attempts=1, latency_ms=100.0)
    assert result["ok"] and result["first_try"]
    assert result["name_ok"] and result["species_ok"] and result["duration_ok"]
    assert result["symptom_f1"] == 1.0
    assert result["hallucinated"] is False
    assert result["non_english"] is False
    assert result["redflag_recall"] is None  # у цьому прикладі тривожних ознак не очікували


def test_second_attempt_is_not_first_try():
    result = score_case(make_case(), make_draft(), attempts=2)
    assert result["ok"] is True
    assert result["first_try"] is False


def test_failed_extraction_counts_as_wrong_everywhere():
    case = make_case(red_flags=[BREATH])
    result = score_case(case, None, error="IntakeExtractionError")
    assert result["ok"] is False
    assert result["first_try"] is False
    assert result["symptom_f1"] == 0.0
    assert result["redflag_recall"] == 0.0  # пропущена тривожна ознака найгірше
    assert result["error"] == "IntakeExtractionError"


def test_hallucinated_symptom_on_message_without_symptoms():
    case = make_case(symptoms=[], name=None, species=None, duration=None)
    result = score_case(
        case, make_draft(symptoms=["cough"], name=None, species=None, duration=None)
    )
    assert result["hallucinated"] is True


def test_no_symptoms_expected_and_none_predicted_is_clean():
    case = make_case(symptoms=[], name=None, species=None, duration=None)
    result = score_case(case, make_draft(symptoms=[], name=None, species=None, duration=None))
    assert result["hallucinated"] is False
    assert result["symptom_f1"] == 1.0


def test_missed_red_flag_gives_zero_recall():
    case = make_case(red_flags=[BREATH])
    result = score_case(case, make_draft(red_flags=[]))
    assert result["redflag_recall"] == 0.0


def test_found_red_flag_gives_full_recall():
    case = make_case(red_flags=[BREATH])
    result = score_case(case, make_draft(red_flags=["Difficulty breathing"]))
    assert result["redflag_recall"] == 1.0


def test_false_alarm_when_no_red_flags_expected():
    result = score_case(make_case(), make_draft(red_flags=["seizure"]))
    assert result["false_alarm"] is True


def test_non_english_terms_are_detected():
    result = score_case(make_case(), make_draft(symptoms=["cough", "кашель"]))
    assert result["non_english"] is True
    result = score_case(make_case(), make_draft(symptoms=["breathing困难"]))
    assert result["non_english"] is True


def test_wrong_duration_and_name_are_reported():
    result = score_case(make_case(), make_draft(name=None, duration=5))
    assert result["name_ok"] is False
    assert result["duration_ok"] is False


# ---------- aggregate ----------


def results_of(*pairs):
    return [score_case(case, draft, attempts=1, latency_ms=ms) for case, draft, ms in pairs]


def test_aggregate_averages_and_percentiles():
    good = (make_case(), make_draft(), 100.0)
    bad = (make_case(), make_draft(symptoms=["fever"]), 300.0)
    agg = aggregate(results_of(good, bad))

    assert agg["n_cases"] == 2
    assert agg["valid_rate"] == 1.0
    assert agg["symptom_f1"] == 0.5  # (1.0 + 0.0) / 2
    assert agg["latency_p50_ms"] == 200.0
    assert agg["latency_p95_ms"] == 300.0


def test_aggregate_uses_the_right_denominator_for_each_metric():
    with_flags = (
        make_case(red_flags=[BREATH]),
        make_draft(red_flags=["difficulty breathing"]),
        1.0,
    )
    no_symptoms = (
        make_case(symptoms=[], name=None, species=None, duration=None),
        make_draft(symptoms=["cough"], name=None, species=None, duration=None),
        1.0,
    )
    agg = aggregate(results_of(with_flags, no_symptoms))

    assert agg["redflag_recall"] == 1.0  # лише приклади, де очікувались red flags
    assert agg["hallucination_rate"] == 1.0  # лише приклади без симптомів
    assert agg["symptom_f1"] == 1.0  # лише приклади з очікуваними симптомами


def test_metric_without_matching_cases_is_none():
    agg = aggregate(results_of((make_case(), make_draft(), 1.0)))
    assert agg["redflag_recall"] is None
    assert agg["hallucination_rate"] is None


def test_failed_cases_reduce_valid_rate_and_are_excluded_from_latency():
    results = [
        score_case(make_case(), make_draft(), attempts=1, latency_ms=100.0),
        score_case(make_case(), None, error="boom"),
    ]
    agg = aggregate(results)
    assert agg["valid_rate"] == 0.5
    assert agg["latency_p50_ms"] == 100.0


def test_aggregate_by_tag_splits_results():
    uk = (make_case(tags=("uk", "typical")), make_draft(), 1.0)
    en = (make_case(tags=("en", "typical")), make_draft(symptoms=["fever"]), 1.0)
    by_tag = aggregate_by_tag(results_of(uk, en))

    assert by_tag["uk"]["symptom_f1"] == 1.0
    assert by_tag["en"]["symptom_f1"] == 0.0
    assert by_tag["typical"]["n_cases"] == 2


def test_worst_cases_puts_failures_first_then_missed_red_flags():
    ok = score_case(make_case(), make_draft(), attempts=1)
    missed_flag = score_case(make_case(red_flags=[BREATH]), make_draft(red_flags=[]), attempts=1)
    failed = score_case(make_case(), None, error="boom")

    ordered = worst_cases([ok, missed_flag, failed], limit=3)

    assert ordered[0] is failed
    assert ordered[1] is missed_flag
    assert ordered[2] is ok
