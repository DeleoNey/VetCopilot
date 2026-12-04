# Фаза 1: знеособлення тексту перед відправкою в модель
import pytest

from app.ai.security import redact_pii


@pytest.mark.parametrize(
    "phone",
    [
        "+380671234567",
        "+380 67 123 45 67",
        "0671234567",
        "067-123-45-67",
        "(067) 123-45-67",
        "+38 (067) 123 45 67",
    ],
)
def test_phone_numbers_are_masked(phone):
    assert redact_pii(f"Call me {phone} please") == "Call me [PHONE] please"


def test_email_is_masked():
    assert redact_pii("write to ivan.petrenko+vet@example.com now") == "write to [EMAIL] now"


def test_phone_and_email_in_one_text():
    result = redact_pii("тел. 0671234567, пошта owner@mail.ua")
    assert result == "тел. [PHONE], пошта [EMAIL]"


@pytest.mark.parametrize(
    "text",
    [
        "Rex coughs for 3 days",
        "температура 39.5, вага 12 кг",
        "the dog is 2 years old",
        "visit on 2026-11-20",
        "порція 150 г двічі на день",
        "Рекс кашляє вже третій день",
    ],
)
def test_medical_numbers_and_plain_text_are_untouched(text):
    assert redact_pii(text) == text


def test_empty_string():
    assert redact_pii("") == ""
