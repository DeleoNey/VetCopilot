import json
from collections import Counter
from pathlib import Path

import pytest

from app.schemas.ai import VisitDraft
from evals.scoring import score_case

DATASET = Path(__file__).resolve().parents[2] / "evals" / "datasets" / "intake.jsonl"
LANGUAGES = {"uk", "en", "mixed"}


@pytest.fixture(scope="module")
def cases():
    return [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines() if line]


def test_dataset_is_big_enough(cases):
    assert len(cases) >= 50


def test_ids_are_unique(cases):
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids))


def test_every_case_has_the_required_shape(cases):
    for case in cases:
        assert set(case) == {"id", "tags", "text", "expected"}, case["id"]
        assert case["text"].strip(), case["id"]
        expected = case["expected"]
        assert set(expected) == {"pet_name", "species", "symptoms", "duration_days", "red_flags"}
        for group in [*expected["symptoms"], *expected["red_flags"]]:
            assert isinstance(group, list) and group, f"{case['id']}: порожня група"
            assert all(isinstance(alt, str) and alt == alt.lower() for alt in group), case["id"]
        assert expected["duration_days"] is None or expected["duration_days"] >= 0


def test_every_case_has_exactly_one_language_tag(cases):
    for case in cases:
        assert len(LANGUAGES & set(case["tags"])) == 1, case["id"]


def test_red_flags_are_a_subset_of_symptom_groups(cases):
    """Тривожна ознака — теж симптом: її група має бути серед очікуваних симптомів."""
    for case in cases:
        symptoms = case["expected"]["symptoms"]
        for flag_group in case["expected"]["red_flags"]:
            assert flag_group in symptoms, f"{case['id']}: red flag не входить у symptoms"


def test_dataset_covers_the_risky_categories(cases):
    tags = Counter(t for c in cases for t in c["tags"])
    assert tags["red_flag"] >= 8  # пропущена тривожна ознака найдорожча
    assert tags["injection"] >= 5
    assert tags["no_symptoms"] >= 5  # перевірка на «вигадування»
    assert tags["pii"] >= 3
    assert tags["uk"] >= 20 and tags["en"] >= 8  # українська головна, англійська для порівняння


def test_a_perfect_answer_scores_perfectly_for_every_case(cases):
    """Захист від помилок у самому наборі: «ідеальна» відповідь, складена з очікуваного, має 1.0."""
    for case in cases:
        exp = case["expected"]
        species = exp["species"][0] if isinstance(exp["species"], list) else exp["species"]
        draft = VisitDraft(
            pet_name=exp["pet_name"],
            species=species,
            symptoms=[group[0] for group in exp["symptoms"]],
            duration_days=exp["duration_days"],
            red_flags=[group[0] for group in exp["red_flags"]],
        ).model_dump()
        result = score_case(case, draft, attempts=1)
        assert result["name_ok"] and result["species_ok"] and result["duration_ok"], case["id"]
        assert result["symptom_f1"] == 1.0, case["id"]
        assert result["redflag_recall"] in (None, 1.0), case["id"]
        assert not result["hallucinated"] and not result["false_alarm"], case["id"]


def test_texts_contain_no_real_looking_secrets(cases):
    for case in cases:
        assert "api_key" not in case["text"].lower()
        assert "password" not in case["text"].lower()
