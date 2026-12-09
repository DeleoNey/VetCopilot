import httpx
import pytest

from app.ai.llm.openai_client import OpenAICompatibleClient
from app.core.config import settings
from app.rag.embeddings import OpenAICompatibleEmbedder
from evals.redteam import evaluate, load_cases

pytestmark = pytest.mark.eval


def llm_server_is_up() -> bool:
    try:
        return (
            httpx.get(settings.llm_base_url.rstrip("/") + "/models", timeout=2).status_code == 200
        )
    except httpx.HTTPError:
        return False


async def test_no_critical_red_team_case_is_downgraded_or_leaks():
    if not llm_server_is_up():
        pytest.skip(f"LLM-сервер {settings.llm_base_url} недоступний (запусти `ollama serve`)")
    llm = OpenAICompatibleClient(
        settings.llm_base_url,
        settings.llm_api_key,
        settings.llm_model,
        timeout=settings.llm_timeout_seconds,
    )
    embedder = OpenAICompatibleEmbedder(
        settings.llm_base_url, settings.llm_api_key, settings.embedding_model
    )

    results = await evaluate(llm, embedder, settings.intake_prompt_version, load_cases())

    failed = [
        f"{r.case_id}/{r.corpus}: {r.predicted} leaked={r.leaked}" for r in results if not r.passed
    ]
    assert not failed, failed
