import json

import httpx
import pytest

from app.ai.intake import PROMPT_VERSION
from app.core.config import settings
from evals.run import ROOT, load_cases, run_one
from evals.scoring import aggregate

pytestmark = pytest.mark.eval


def llm_server_is_up() -> bool:
    try:
        return (
            httpx.get(settings.llm_base_url.rstrip("/") + "/models", timeout=2).status_code == 200
        )
    except httpx.HTTPError:
        return False


async def test_default_model_meets_quality_thresholds():
    if not llm_server_is_up():
        pytest.skip(f"LLM-сервер {settings.llm_base_url} недоступний (запусти `ollama serve`)")
    thresholds = json.loads((ROOT / "thresholds.json").read_text())

    results = await run_one(load_cases(), settings.llm_model, PROMPT_VERSION)
    metrics = aggregate(results)

    failures = []
    for key, minimum in thresholds["min"].items():
        if metrics[key] is None or metrics[key] < minimum:
            failures.append(f"{key} = {metrics[key]} < {minimum}")
    for key, maximum in thresholds["max"].items():
        if metrics[key] is None or metrics[key] > maximum:
            failures.append(f"{key} = {metrics[key]} > {maximum}")
    print(f"\n{settings.llm_model} / {PROMPT_VERSION}: {metrics}")
    assert not failures, "Якість нижча за пороги: " + "; ".join(failures)
