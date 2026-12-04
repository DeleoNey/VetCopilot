# Фаза 1: схеми витягування (вхід, чернетка візиту, відповідь)
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.schemas.ai import IntakeRequest, VisitDraft
from app.schemas.visit import VisitCreate

# ---------- VisitDraft ----------


def test_draft_defaults_when_nothing_is_known():
    draft = VisitDraft()
    assert draft.pet_name is None
    assert draft.species is None
    assert draft.symptoms == []
    assert draft.duration_days is None
    assert draft.severity_hint == "unknown"
    assert draft.red_flags == []


def test_symptoms_are_normalized_and_deduplicated():
    draft = VisitDraft(symptoms=[" Cough ", "cough", "Loss of Appetite"])
    assert draft.symptoms == ["cough", "loss of appetite"]


def test_red_flags_are_normalized_too():
    assert VisitDraft(red_flags=["  Seizure "]).red_flags == ["seizure"]


def test_extra_fields_from_the_model_are_rejected():
    """Модель не може підсунути поля, яких ми не просили (наприклад, «diagnosis»)."""
    with pytest.raises(ValidationError, match="extra_forbidden"):
        VisitDraft(symptoms=["cough"], diagnosis="kennel cough")


@pytest.mark.parametrize("days", [-1, 3651])
def test_duration_must_be_in_a_sane_range(days):
    with pytest.raises(ValidationError):
        VisitDraft(duration_days=days)


def test_severity_must_be_one_of_known_values():
    with pytest.raises(ValidationError):
        VisitDraft(severity_hint="catastrophic")


def test_blank_symptom_is_rejected():
    with pytest.raises(ValidationError):
        VisitDraft(symptoms=["   "])


def test_too_many_symptoms_are_rejected():
    with pytest.raises(ValidationError):
        VisitDraft(symptoms=[f"symptom {i}" for i in range(21)])


def test_json_schema_lists_all_fields_for_the_model():
    schema = VisitDraft.model_json_schema()
    assert set(schema["properties"]) == {
        "pet_name", "species", "symptoms", "duration_days", "severity_hint", "red_flags",
    }
    assert schema.get("additionalProperties") is False


def test_draft_symptoms_can_feed_visit_create():
    """Чернетка сумісна з уже наявною схемою візиту (ДЗ 1)."""
    draft = VisitDraft(symptoms=["Cough", "fever"])
    visit = VisitCreate(
        pet_id=1,
        symptoms=draft.symptoms,
        visit_date=datetime.now(UTC) - timedelta(hours=1),
    )
    assert visit.symptoms == ["cough", "fever"]


# ---------- IntakeRequest ----------


def test_request_text_is_stripped():
    assert IntakeRequest(text="  Rex coughs  ").text == "Rex coughs"


@pytest.mark.parametrize("text", ["", "   ", "x" * 4001])
def test_request_text_limits(text):
    with pytest.raises(ValidationError):
        IntakeRequest(text=text)


def test_request_text_at_the_limit_is_accepted():
    assert len(IntakeRequest(text="x" * 4000).text) == 4000


def test_request_rejects_extra_fields():
    with pytest.raises(ValidationError):
        IntakeRequest(text="hi", model="gpt-whatever")
