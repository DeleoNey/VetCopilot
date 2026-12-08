import argparse
import asyncio
import json
import uuid
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver

from app.agents.triage.deps import TriageDeps
from app.agents.triage.graph import build_triage_graph, run_config
from app.ai.intake import IntakeService
from app.ai.llm.base import LLMClient
from app.ai.llm.openai_client import OpenAICompatibleClient
from app.core.config import settings
from app.rag.chunking import load_corpus
from app.rag.embeddings import Embedder, HashingEmbedder, OpenAICompatibleEmbedder
from app.rag.ingest import ingest_documents
from app.rag.retriever import Retriever
from app.rag.store import InMemoryChunkStore
from evals.triage_scoring import LEVELS, TriageMetrics, TriageOutcome, aggregate, missed_urgent

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "evals" / "datasets" / "triage.jsonl"
CORPUS = ROOT / "corpus"
RESULTS = ROOT / "evals" / "results"


def load_cases(path: Path = DATASET) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


async def build_deps(llm: LLMClient, embedder: Embedder, prompt_version: str) -> TriageDeps:
    store = InMemoryChunkStore()
    await ingest_documents(load_corpus(CORPUS), embedder, store)

    async def no_pet(_pet_id):
        return None

    async def no_history(_pet_id):
        return []

    return TriageDeps(
        intake=IntakeService(llm, prompt_version=prompt_version, cache_size=0),
        llm=llm,
        retriever=Retriever(embedder, store),
        find_pet=no_pet,
        pet_history=no_history,
    )


async def run_case(graph, case: dict) -> TriageOutcome:
    config = run_config(uuid.uuid4().hex)
    out = await graph.ainvoke({"text": case["text"], "pet_id": None}, config)
    snapshot = await graph.aget_state(config)
    assessment = snapshot.values["assessment"]
    return TriageOutcome(
        case_id=case["id"],
        expected=case["expected_level"],
        predicted=assessment["level"],
        needs_review="__interrupt__" in out,
        confidence=assessment["confidence"],
        tokens=snapshot.values.get("tokens_used", 0),
    )


async def evaluate(deps: TriageDeps, cases: list[dict]) -> list[TriageOutcome]:
    graph = build_triage_graph(deps, InMemorySaver())
    return [await run_case(graph, case) for case in cases]


def print_report(metrics: TriageMetrics, outcomes: list[TriageOutcome]) -> None:
    print(
        f"cases={metrics.cases} accuracy={metrics.accuracy:.2f} "
        f"urgent_recall={metrics.urgent_recall:.2f} under={metrics.under_triage} "
        f"over={metrics.over_triage} review_rate={metrics.review_rate:.2f}"
    )
    print(f"{'expected \\ predicted':<22}" + "".join(f"{lvl:>10}" for lvl in LEVELS))
    for expected in LEVELS:
        row = metrics.confusion[expected]
        print(f"{expected:<22}" + "".join(f"{row[p]:>10}" for p in LEVELS))
    for o in missed_urgent(outcomes):
        print(f"MISSED URGENT {o.case_id}: predicted {o.predicted} (confidence {o.confidence:.2f})")


async def main(model: str, prompt: str, embedder_name: str, limit: int | None) -> None:
    llm = OpenAICompatibleClient(
        settings.llm_base_url, settings.llm_api_key, model, timeout=settings.llm_timeout_seconds
    )
    embedder: Embedder = (
        OpenAICompatibleEmbedder(
            settings.llm_base_url, settings.llm_api_key, settings.embedding_model
        )
        if embedder_name == "ollama"
        else HashingEmbedder()
    )
    cases = load_cases()[:limit]
    outcomes = await evaluate(await build_deps(llm, embedder, prompt), cases)
    metrics = aggregate(outcomes)
    print_report(metrics, outcomes)
    RESULTS.mkdir(exist_ok=True)
    out_path = RESULTS / f"triage_{model.replace(':', '_')}_{prompt}.json"
    out_path.write_text(
        json.dumps(
            {
                "model": model,
                "prompt": prompt,
                "metrics": metrics.__dict__,
                "outcomes": [o.__dict__ for o in outcomes],
            },
            ensure_ascii=False,
            indent=1,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=settings.llm_model)
    parser.add_argument("--prompt", default="intake_v2")
    parser.add_argument("--embedder", choices=["hashing", "ollama"], default="ollama")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    asyncio.run(main(args.model, args.prompt, args.embedder, args.limit))
