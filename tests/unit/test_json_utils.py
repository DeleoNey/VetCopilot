# Фаза 1: дістаємо JSON із «брудної» відповіді малих моделей
import pytest

from app.ai.json_utils import extract_json


def test_plain_json():
    assert extract_json('{"a": 1}') == {"a": 1}


def test_markdown_fence():
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}


def test_text_around_the_object():
    assert extract_json('Sure! Here you go: {"a": 1} Hope it helps.') == {"a": 1}


def test_nested_objects_and_lists():
    text = '```json\n{"a": {"b": [1, 2, {"c": 3}]}, "d": "}"}\n```'
    assert extract_json(text) == {"a": {"b": [1, 2, {"c": 3}]}, "d": "}"}


@pytest.mark.parametrize("text", ["", "no json here", "{not valid json}", '{"a": 1', "}{"])
def test_garbage_raises_value_error(text):
    with pytest.raises(ValueError):
        extract_json(text)
