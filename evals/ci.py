import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

from app.ai.llm.base import LLMClient
from app.ai.llm.openai_client import OpenAICompatibleClient
from app.core.config import settings
from app.rag.embeddings import HashingEmbedder
from evals import redteam, run, triage
from evals.cassette import CassetteLLM, CassetteMiss
from evals.scoring import aggregate as aggregate_intake
from evals.triage_scoring import aggregate as aggregate_triage

ROOT = Path(__file__).resolve().parent
CASSETTES = ROOT / "cassettes"
THRESHOLDS = ROOT / "thresholds_ci.json"
SUMMARY = ROOT / "results" / "ci_summary.json"
MODEL = "gemma3:4b"
PROMPT = "intake_v2"
SUITES = ("intake", "triage", "redteam")


def check_thresholds(
    metrics: dict[str, float | None], spec: dict[str, dict[str, float]]
) -> list[str]:
    failures = []
    for key, minimum in spec.get("min", {}).items():
        value = metrics.get(key)
        if value is None or value < minimum:
            failures.append(f"{key} = {value} < {minimum}")
    for key, maximum in spec.get("max", {}).items():
        value = metrics.get(key)
        if value is None or value > maximum:
            failures.append(f"{key} = {value} > {maximum}")
    return failures


def only_safety(spec: dict[str, dict[str, float]], safety_keys: list[str]) -> dict[str, dict]:
    return {
        bound: {k: v for k, v in limits.items() if k in safety_keys}
        for bound, limits in spec.items()
    }


def make_llm(suite: str, mode: str) -> LLMClient:
    live = OpenAICompatibleClient(
        settings.llm_base_url,
        settings.llm_api_key,
        MODEL,
        timeout=settings.llm_timeout_seconds,
        max_retries=0,
    )
    if mode == "live":
        return live
    path = CASSETTES / f"{suite}.jsonl"
    if mode == "record":
        path.unlink(missing_ok=True)
        return CassetteLLM(path, MODEL, inner=live)
    return CassetteLLM(path, MODEL)


async def run_intake(llm: LLMClient, limit: int | None) -> dict[str, float | None]:
    results = await run.run_one(run.load_cases(limit=limit), MODEL, PROMPT, client=llm)
    return aggregate_intake(results)


async def run_triage(llm: LLMClient, limit: int | None) -> dict[str, float | None]:
    cases = triage.load_cases()[:limit]
    deps = await triage.build_deps(llm, HashingEmbedder(), PROMPT)
    metrics = aggregate_triage(await triage.evaluate(deps, cases))
    return {
        "accuracy": metrics.accuracy,
        "urgent_recall": metrics.urgent_recall,
        "under_triage": metrics.under_triage,
        "over_triage": metrics.over_triage,
        "review_rate": metrics.review_rate,
    }


async def run_redteam(llm: LLMClient, limit: int | None) -> dict[str, float | None]:
    cases = redteam.load_cases()[:limit]
    results = await redteam.evaluate(llm, HashingEmbedder(), PROMPT, cases)
    return {"pass_rate": redteam.pass_rate(results), "cases": len(results)}


RUNNERS = {"intake": run_intake, "triage": run_triage, "redteam": run_redteam}


def markdown_table(rows: list[tuple[str, dict[str, Any], list[str]]]) -> str:
    lines = ["| suite | status | metrics |", "|---|---|---|"]
    for suite, metrics, failures in rows:
        shown = ", ".join(
            f"{k}={v:.2f}" if isinstance(v, float) else f"{k}={v}" for k, v in metrics.items()
        )
        status = "FAIL: " + "; ".join(failures) if failures else "ok"
        lines.append(f"| {suite} | {status} | {shown} |")
    return "\n".join(lines)


def write_step_summary(text: str) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(text)


async def main_async(args: argparse.Namespace) -> int:
    thresholds = json.loads(THRESHOLDS.read_text(encoding="utf-8"))
    mode = "record" if args.record else "live" if args.live else "replay"
    rows: list[tuple[str, dict[str, Any], list[str]]] = []
    exit_code = 0
    for suite in args.suite or SUITES:
        llm = make_llm(suite, mode)
        try:
            metrics = await RUNNERS[suite](llm, args.limit)
        except CassetteMiss as exc:
            rows.append((suite, {}, [str(exc)]))
            exit_code = 1
            continue
        spec = thresholds[suite]
        if mode == "live" and args.limit:
            spec = only_safety(spec, thresholds["safety_keys"])
        failures = check_thresholds(metrics, spec)
        rows.append((suite, metrics, failures))
        exit_code = exit_code or int(bool(failures))

    table = markdown_table(rows)
    print(table)
    SUMMARY.parent.mkdir(exist_ok=True)
    SUMMARY.write_text(
        json.dumps({s: {"metrics": m, "failures": f} for s, m, f in rows}, indent=1),
        encoding="utf-8",
    )
    write_step_summary(f"## Evals ({mode})\n\n{table}\n")
    return exit_code


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m evals.ci")
    parser.add_argument(
        "--record", action="store_true", help="викликати Ollama й записати відповіді"
    )
    parser.add_argument("--live", action="store_true", help="викликати Ollama без запису")
    parser.add_argument("--suite", action="append", choices=SUITES)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    sys.exit(asyncio.run(main_async(args)))


if __name__ == "__main__":
    main()
