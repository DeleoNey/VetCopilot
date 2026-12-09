"""Запуск evals для витягування даних.

Приклади:
    uv run python -m evals.run --model gemma3:4b --prompt intake_v1
    uv run python -m evals.run --model qwen2.5:3b --model gemma3:4b --prompt intake_v1 --prompt intake_v2
    uv run python -m evals.run --model gemma3:4b --limit 10          # швидка перевірка
"""

import argparse
import asyncio
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.ai.intake import IntakeService
from app.ai.llm.base import LLMClient
from app.ai.llm.openai_client import OpenAICompatibleClient
from app.core.config import settings
from app.core.exceptions import DomainError
from evals.scoring import aggregate, aggregate_by_tag, score_case, worst_cases

ROOT = Path(__file__).resolve().parent
DATASET = ROOT / "datasets" / "intake.jsonl"
RESULTS_DIR = ROOT / "results"

# Метрики для зведеної таблиці: (ключ, заголовок, «більше = краще»)
SUMMARY_COLUMNS = [
    ("valid_rate", "valid", True),
    ("first_try_rate", "1st try", True),
    ("symptom_f1", "symptom F1", True),
    ("redflag_recall", "red-flag recall", True),
    ("pet_name_acc", "name", True),
    ("species_acc", "species", True),
    ("duration_acc", "duration", True),
    ("hallucination_rate", "halluc.", False),
    ("false_alarm_rate", "false alarm", False),
    ("non_english_rate", "non-EN", False),
    ("latency_p50_ms", "p50 ms", False),
    ("latency_p95_ms", "p95 ms", False),
]


def load_cases(path: Path = DATASET, limit: int | None = None) -> list[dict[str, Any]]:
    cases = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return cases[:limit] if limit else cases


async def run_one(
    cases: list[dict[str, Any]], model: str, prompt_version: str, client: LLMClient | None = None
) -> list[dict[str, Any]]:
    client = client or OpenAICompatibleClient(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model=model,
        timeout=settings.llm_timeout_seconds,
        max_retries=0,
    )
    service = IntakeService(client, prompt_version=prompt_version, max_attempts=2, cache_size=0)
    results = []
    for case in cases:
        started = time.perf_counter()
        try:
            response = await service.extract(case["text"])
        except DomainError as exc:
            results.append(
                score_case(
                    case,
                    None,
                    latency_ms=(time.perf_counter() - started) * 1000,
                    error=type(exc).__name__,
                )
                | {"text": case["text"], "predicted": None}
            )
            continue
        draft = response.draft.model_dump()
        results.append(
            score_case(
                case,
                draft,
                attempts=response.meta.attempts,
                latency_ms=response.meta.latency_ms,
                prompt_tokens=response.meta.prompt_tokens,
                completion_tokens=response.meta.completion_tokens,
            )
            | {"text": case["text"], "predicted": draft}
        )
    return results


def fmt(value: float | None) -> str:
    if value is None:
        return "-"
    return f"{value:.0f}" if value >= 100 else f"{value:.2f}"


def summary_table(runs: list[dict[str, Any]]) -> str:
    header = ["model", "prompt", *[title for _, title, _ in SUMMARY_COLUMNS]]
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for run in runs:
        cells = [run["model"], run["prompt"]] + [
            fmt(run["aggregate"][key]) for key, _, _ in SUMMARY_COLUMNS
        ]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def failures_report(run: dict[str, Any], limit: int = 8) -> str:
    lines = [f"\n### {run['model']} / {run['prompt']}: найгірші приклади"]
    for r in worst_cases(run["results"], limit):
        if r["ok"] and r["symptom_f1"] == 1.0 and r["redflag_recall"] in (None, 1.0):
            continue
        predicted = r["predicted"]
        lines.append(
            f"- {r['id']} F1={r['symptom_f1']:.2f} red-flag={r['redflag_recall']} "
            f"err={r['error']} | {r['text'][:60]!r} -> "
            f"{(predicted or {}).get('symptoms')} / flags {(predicted or {}).get('red_flags')}"
        )
    return "\n".join(lines)


async def main_async(args: argparse.Namespace) -> None:
    cases = load_cases(limit=args.limit)
    RESULTS_DIR.mkdir(exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    runs = []
    for model in args.model:
        for prompt in args.prompt:
            print(f"-> {model} / {prompt} ({len(cases)} прикладів)...", flush=True)
            results = await run_one(cases, model, prompt)
            run = {
                "model": model,
                "prompt": prompt,
                "aggregate": aggregate(results),
                "by_tag": aggregate_by_tag(results),
                "results": results,
            }
            runs.append(run)
            safe_model = model.replace(":", "-").replace("/", "-")
            out = RESULTS_DIR / f"{stamp}_{safe_model}_{prompt}.json"
            out.write_text(json.dumps(run, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n" + summary_table(runs))
    for run in runs:
        print(failures_report(run))


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--model", action="append", help="назва моделі в Ollama (можна кілька)")
    parser.add_argument("--prompt", action="append", help="версія промпту (можна кілька)")
    parser.add_argument("--limit", type=int, help="лише перші N прикладів")
    args = parser.parse_args()
    args.model = args.model or [settings.llm_model]
    args.prompt = args.prompt or ["intake_v1"]
    asyncio.run(main_async(args))


if __name__ == "__main__":
    main()
