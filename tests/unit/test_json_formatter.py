# ДЗ 5: JSON-формат логів
import json
import logging
import sys
from datetime import UTC, datetime

from app.core.logging_setup import JsonFormatter, request_id_var


def make_record(message="hello %s", args=("world",), level=logging.INFO, exc_info=None, **extra):
    record = logging.LogRecord("app.test", level, __file__, 1, message, args, exc_info)
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_output_is_one_json_object_with_core_fields():
    line = JsonFormatter().format(make_record(request_id="abc"))
    data = json.loads(line)

    assert "\n" not in line
    assert data["level"] == "INFO"
    assert data["logger"] == "app.test"
    assert data["message"] == "hello world"
    assert data["request_id"] == "abc"
    assert "time" in data


def test_request_id_defaults_to_dash_outside_of_request():
    data = json.loads(JsonFormatter().format(make_record()))
    assert data["request_id"] == "-"


def test_extra_fields_are_included():
    data = json.loads(JsonFormatter().format(make_record(visit_id=5, pet_id=2)))
    assert data["visit_id"] == 5
    assert data["pet_id"] == 2


def test_non_serializable_extras_do_not_crash_formatting():
    data = json.loads(JsonFormatter().format(make_record(when=datetime(2026, 1, 1, tzinfo=UTC))))
    assert "2026-01-01" in data["when"]


def test_exception_info_is_included():
    try:
        raise ValueError("boom")
    except ValueError:
        record = make_record(level=logging.ERROR, exc_info=sys.exc_info())

    data = json.loads(JsonFormatter().format(record))

    assert "ValueError: boom" in data["exception"]


def test_non_ascii_text_is_kept_readable():
    line = JsonFormatter().format(make_record("Візит створено", ()))
    assert "Візит створено" in line


def test_request_id_context_variable_default():
    assert request_id_var.get() == "-"
