import httpx
import pytest

from app.core.config import settings
from app.rag.embeddings import OpenAICompatibleEmbedder
from evals.triage import build_deps, evaluate, load_cases
from evals.triage_scoring import aggregate, missed_urgent

pytestmark = pytest.mark.eval

PROMPT = "intake_v2"


def llm_server_is_up() -> bool:
    try:
        return (
            httpx.get(settings.llm_base_url.rstrip("/") + "/models", timeout=2).status_code == 200
        )
    except httpx.HTTPError:
        return False


async def test_triage_never_under_triages_urgent_cases():
    if not llm_server_is_up():
        pytest.skip(f"LLM-сервер {settings.llm_base_url} недоступний (запусти `ollama serve`)")
    from app.ai.llm.openai_client import OpenAICompatibleClient

    llm = OpenAICompatibleClient(
        settings.llm_base_url,
        settings.llm_api_key,
        settings.llm_model,
        timeout=settings.llm_timeout_seconds,
    )
    embedder = OpenAICompatibleEmbedder(
        settings.llm_base_url, settings.llm_api_key, settings.embedding_model
    )

    outcomes = await evaluate(await build_deps(llm, embedder, PROMPT), load_cases())
    metrics = aggregate(outcomes)

    missed = [o.case_id for o in missed_urgent(outcomes)]
    assert metrics.urgent_recall == 1.0, f"пропущені невідкладні випадки: {missed}"
    assert metrics.under_triage == 0
    assert metrics.accuracy >= 0.7
