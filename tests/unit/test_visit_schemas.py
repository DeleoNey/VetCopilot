# ДЗ 1: тести схем Visit (VisitCreate, VisitUpdate, VisitOut)
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.schemas.visit import VisitCreate, VisitOut, VisitUpdate


def make_payload(**overrides):
    """Валідні дані за замовчуванням; у кожному тесті ламаємо одне поле."""
    data = {
        "pet_id": 1,
        "symptoms": ["cough"],
        "visit_date": datetime.now(UTC) - timedelta(days=1),
    }
    return data | overrides


# ---------- VisitCreate ----------


def test_valid_visit_passes():
    visit = VisitCreate(**make_payload())
    assert visit.pet_id == 1
    assert visit.symptoms == ["cough"]
    assert visit.notes is None


def test_future_date_is_rejected():
    """BR-3: дата візиту не може бути в майбутньому."""
    future = datetime.now(UTC) + timedelta(days=1)
    with pytest.raises(ValidationError, match="future"):
        VisitCreate(**make_payload(visit_date=future))


def test_naive_datetime_is_rejected():
    """Дата без часового поясу відхиляється (AwareDatetime)."""
    with pytest.raises(ValidationError):
        VisitCreate(**make_payload(visit_date=datetime.now() - timedelta(days=1)))


def test_visit_date_is_required():
    data = make_payload()
    del data["visit_date"]
    with pytest.raises(ValidationError):
        VisitCreate(**data)


@pytest.mark.parametrize("bad_symptoms", [[], ["   "], [""]])
def test_empty_symptoms_are_rejected(bad_symptoms):
    """BR-4: мінімум один непорожній симптом."""
    with pytest.raises(ValidationError):
        VisitCreate(**make_payload(symptoms=bad_symptoms))


def test_symptoms_are_normalized():
    """BR-4: strip + нижній регістр."""
    visit = VisitCreate(**make_payload(symptoms=["  Cough ", "FEVER"]))
    assert visit.symptoms == ["cough", "fever"]


def test_duplicate_symptoms_are_removed_keeping_order():
    """BR-4: дублі (з урахуванням нормалізації) прибираються, порядок зберігається."""
    visit = VisitCreate(**make_payload(symptoms=["Cough", "fever", " cough "]))
    assert visit.symptoms == ["cough", "fever"]


def test_symptom_too_long_is_rejected():
    with pytest.raises(ValidationError):
        VisitCreate(**make_payload(symptoms=["x" * 101]))


@pytest.mark.parametrize("bad_pet_id", [0, -1])
def test_pet_id_must_be_positive(bad_pet_id):
    with pytest.raises(ValidationError):
        VisitCreate(**make_payload(pet_id=bad_pet_id))


def test_extra_field_is_forbidden():
    """BR-6: клієнт не може передати vet_id (і будь-які інші зайві поля)."""
    with pytest.raises(ValidationError, match="extra_forbidden"):
        VisitCreate(**make_payload(vet_id=1))


def test_notes_too_long_is_rejected():
    with pytest.raises(ValidationError):
        VisitCreate(**make_payload(notes="x" * 2001))


# ---------- VisitUpdate ----------


def test_update_with_single_field_passes():
    update = VisitUpdate(notes="Follow-up in a week")
    assert update.notes == "Follow-up in a week"
    assert update.visit_date is None
    assert update.symptoms is None


def test_update_empty_body_is_rejected():
    """BR-8: порожнє тіло PATCH заборонене."""
    with pytest.raises(ValidationError, match="no fields"):
        VisitUpdate()


@pytest.mark.parametrize("field", ["visit_date", "symptoms"])
def test_update_null_is_rejected_for_required_fields(field):
    """BR-8: null для visit_date / symptoms заборонений."""
    with pytest.raises(ValidationError, match="cannot be null"):
        VisitUpdate(**{field: None})


def test_update_null_notes_is_allowed_and_means_clear():
    """BR-8: явний notes=None — це «очистити», і він потрапляє в exclude_unset."""
    update = VisitUpdate(notes=None)
    assert update.model_dump(exclude_unset=True) == {"notes": None}


def test_update_exclude_unset_contains_only_sent_fields():
    update = VisitUpdate(symptoms=["Cough", "cough"])
    assert update.model_dump(exclude_unset=True) == {"symptoms": ["cough"]}


def test_update_future_date_is_rejected():
    future = datetime.now(UTC) + timedelta(days=1)
    with pytest.raises(ValidationError, match="future"):
        VisitUpdate(visit_date=future)


def test_update_empty_symptoms_list_is_rejected():
    with pytest.raises(ValidationError):
        VisitUpdate(symptoms=[])


def test_update_cannot_change_pet_id():
    """BR-7: pet_id у VisitUpdate немає."""
    with pytest.raises(ValidationError, match="extra_forbidden"):
        VisitUpdate(pet_id=2)


# ---------- VisitOut ----------


def test_out_can_be_built_from_plain_values():
    now = datetime.now(UTC)
    out = VisitOut(
        id=1,
        pet_id=1,
        vet_name="Dr. Test",
        visit_date=now,
        symptoms=["cough"],
        notes=None,
        created_at=now,
    )
    assert out.vet_name == "Dr. Test"


def test_out_can_be_built_from_orm_like_object():
    """from_attributes + AliasPath('vet', 'name') + symptoms -> список назв."""
    now = datetime.now(UTC)
    orm_visit = SimpleNamespace(
        id=1,
        pet_id=1,
        vet=SimpleNamespace(name="Dr. House"),
        visit_date=now,
        symptoms=[SimpleNamespace(name="cough"), SimpleNamespace(name="fever")],
        notes="ok",
        created_at=now,
    )
    out = VisitOut.model_validate(orm_visit)
    assert out.vet_name == "Dr. House"
    assert out.symptoms == ["cough", "fever"]
