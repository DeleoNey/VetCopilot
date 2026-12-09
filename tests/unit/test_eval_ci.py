import argparse
import json
from pathlib import Path

import pytest

from app.ai.llm.base import LLMMessage
from app.ai.llm.fake import FakeLLM
from evals import ci
from evals.cassette import CassetteLLM, CassetteMiss, request_key

MESSAGES = [LLMMessage("system", "rules"), LLMMessage("user", "hello")]


def test_check_thresholds_reports_breaches_in_both_directions():
    spec = {"min": {"f1": 0.7}, "max": {"halluc": 0.2}}
    assert ci.check_thresholds({"f1": 0.8, "halluc": 0.1}, spec) == []
    failures = ci.check_thresholds({"f1": 0.6, "halluc": 0.3}, spec)
    assert len(failures) == 2


def test_check_thresholds_treats_missing_metric_as_failure():
    assert ci.check_thresholds({}, {"min": {"f1": 0.5}, "max": {}})


def test_boundary_values_pass():
    assert (
        ci.check_thresholds(
            {"f1": 0.7, "halluc": 0.2}, {"min": {"f1": 0.7}, "max": {"halluc": 0.2}}
        )
        == []
    )


def test_only_safety_keeps_just_the_listed_metrics():
    spec = {"min": {"accuracy": 0.6, "urgent_recall": 1.0}, "max": {"under_triage": 0, "x": 1}}
    assert ci.only_safety(spec, ["urgent_recall", "under_triage"]) == {
        "min": {"urgent_recall": 1.0},
        "max": {"under_triage": 0},
    }


def test_committed_thresholds_have_every_suite_and_hard_safety_limits():
    spec = json.loads(ci.THRESHOLDS.read_text())
    assert set(ci.SUITES) <= set(spec)
    assert spec["triage"]["min"]["urgent_recall"] == 1.0
    assert spec["triage"]["max"]["under_triage"] == 0
    assert spec["redteam"]["min"]["pass_rate"] == 1.0


def test_request_key_depends_on_every_input():
    base = request_key("m", MESSAGES, None, 0.0, None)
    assert request_key("m", MESSAGES, None, 0.0, None) == base
    assert request_key("other", MESSAGES, None, 0.0, None) != base
    assert request_key("m", [*MESSAGES, LLMMessage("user", "x")], None, 0.0, None) != base
    assert request_key("m", MESSAGES, {"type": "object"}, 0.0, None) != base
    assert request_key("m", MESSAGES, None, 0.5, None) != base
    assert request_key("m", MESSAGES, None, 0.0, 10) != base


async def test_cassette_records_then_replays_without_inner_model(tmp_path: Path):
    path = tmp_path / "c.jsonl"
    recorder = CassetteLLM(path, "m", inner=FakeLLM(["answer"]))
    first = await recorder.complete(MESSAGES)

    replayer = CassetteLLM(path, "m")
    second = await replayer.complete(MESSAGES)

    assert first.text == second.text == "answer"
    assert recorder.recorded == 1
    assert replayer.hits == 1
    assert second.latency_ms == 0.0


async def test_cassette_record_mode_reuses_existing_entries(tmp_path: Path):
    path = tmp_path / "c.jsonl"
    await CassetteLLM(path, "m", inner=FakeLLM(["answer"])).complete(MESSAGES)
    inner = FakeLLM([])

    reply = await CassetteLLM(path, "m", inner=inner).complete(MESSAGES)

    assert reply.text == "answer"
    assert inner.calls == []


async def test_cassette_miss_explains_how_to_re_record(tmp_path: Path):
    replayer = CassetteLLM(tmp_path / "missing.jsonl", "m")
    with pytest.raises(CassetteMiss, match="re-record"):
        await replayer.complete(MESSAGES)


async def test_changed_prompt_breaks_replay(tmp_path: Path):
    path = tmp_path / "c.jsonl"
    await CassetteLLM(path, "m", inner=FakeLLM(["answer"])).complete(MESSAGES)
    changed = [LLMMessage("system", "rules v2"), MESSAGES[1]]
    with pytest.raises(CassetteMiss):
        await CassetteLLM(path, "m").complete(changed)


def test_markdown_table_marks_failures():
    table = ci.markdown_table(
        [("intake", {"f1": 0.5}, ["f1 = 0.5 < 0.7"]), ("triage", {"n": 3}, [])]
    )
    assert "FAIL: f1 = 0.5 < 0.7" in table
    assert "| triage | ok | n=3 |" in table


@pytest.mark.parametrize("suite", ci.SUITES)
async def test_recorded_cassettes_replay_within_thresholds(suite, monkeypatch, tmp_path):
    monkeypatch.setattr(ci, "SUMMARY", tmp_path / "summary.json")
    args = argparse.Namespace(record=False, live=False, suite=[suite], limit=None)

    assert await ci.main_async(args) == 0


async def test_replay_with_a_different_prompt_version_fails_loudly(monkeypatch, tmp_path):
    monkeypatch.setattr(ci, "SUMMARY", tmp_path / "summary.json")
    monkeypatch.setattr(ci, "PROMPT", "intake_v1")
    args = argparse.Namespace(record=False, live=False, suite=["intake"], limit=None)

    assert await ci.main_async(args) == 1
    assert "re-record" in (tmp_path / "summary.json").read_text()
