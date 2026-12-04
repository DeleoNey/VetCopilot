"""Оцінювання результатів витягування. Чисті функції без мережі: їх легко тестувати.

Очікуваний результат у наборі описує симптоми й тривожні ознаки як «групи»: одну й ту саму
ознаку модель може назвати по-різному ("cough" / "coughing"), тому група містить допустимі назви.
"""

import re
import statistics
from collections.abc import Sequence
from typing import Any

SPECIES_ALIASES = {"puppy": "dog", "canine": "dog", "kitten": "cat", "feline": "cat"}
_NON_ASCII = re.compile(r"[^\x00-\x7f]")


def norm(value: str | None) -> str | None:
    return None if value is None else value.strip().lower()


def name_ok(expected: str | None, predicted: str | None) -> bool:
    return norm(expected) == norm(predicted)


def species_ok(expected: str | list[str] | None, predicted: str | None) -> bool:
    got = SPECIES_ALIASES.get(norm(predicted) or "", norm(predicted))
    if expected is None:
        return got is None
    allowed = [expected] if isinstance(expected, str) else expected
    return got in {norm(x) for x in allowed}


def term_matches(term: str, alternatives: Sequence[str]) -> bool:
    """Термін збігається з групою, якщо дорівнює одній із назв або містить її ("dry cough" ⊃ "cough")."""
    t = norm(term) or ""
    return any(t == a or a in t for a in (norm(x) for x in alternatives))


def match_groups(predicted: Sequence[str], groups: Sequence[Sequence[str]]) -> tuple[int, int]:
    """(скільки груп знайдено, скільки передбачених термінів потрапило хоча б в одну групу)."""
    groups_found = sum(any(term_matches(p, g) for p in predicted) for g in groups)
    terms_matching = sum(any(term_matches(p, g) for g in groups) for p in predicted)
    return groups_found, terms_matching


def precision_recall_f1(
    predicted: Sequence[str], groups: Sequence[Sequence[str]]
) -> tuple[float, float, float]:
    found, matching = match_groups(predicted, groups)
    recall = found / len(groups) if groups else 1.0
    if predicted:
        precision = matching / len(predicted)
    else:
        precision = 1.0 if not groups else 0.0
    f1 = 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)
    return precision, recall, f1


def score_case(
    case: dict[str, Any],
    draft: dict[str, Any] | None,
    *,
    attempts: int | None = None,
    latency_ms: float | None = None,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    """Метрики одного прикладу. `draft=None` означає, що сервіс не повернув валідного результату."""
    exp = case["expected"]
    exp_symptoms, exp_flags = exp["symptoms"], exp["red_flags"]
    base = {
        "id": case["id"],
        "tags": case["tags"],
        "ok": draft is not None,
        "error": error,
        "attempts": attempts,
        "first_try": draft is not None and attempts == 1,
        "latency_ms": latency_ms,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "has_expected_symptoms": bool(exp_symptoms),
        "has_expected_red_flags": bool(exp_flags),
    }
    if draft is None:
        return base | {
            "name_ok": False, "species_ok": False, "duration_ok": False,
            "symptom_precision": 0.0, "symptom_recall": 0.0, "symptom_f1": 0.0,
            "hallucinated": False,
            "redflag_recall": 0.0 if exp_flags else None,
            "false_alarm": False,
            "non_english": False,
        }  # fmt: skip

    symptoms, flags = draft["symptoms"], draft["red_flags"]
    precision, recall, f1 = precision_recall_f1(symptoms, exp_symptoms)
    flag_found, _ = match_groups(flags, exp_flags)
    return base | {
        "name_ok": name_ok(exp["pet_name"], draft["pet_name"]),
        "species_ok": species_ok(exp["species"], draft["species"]),
        "duration_ok": exp["duration_days"] == draft["duration_days"],
        "symptom_precision": precision,
        "symptom_recall": recall,
        "symptom_f1": f1,
        "hallucinated": not exp_symptoms and bool(symptoms),
        "redflag_recall": (flag_found / len(exp_flags)) if exp_flags else None,
        "false_alarm": not exp_flags and bool(flags),
        "non_english": any(_NON_ASCII.search(t) for t in [*symptoms, *flags]),
    }


def _mean(values: Sequence[float | bool | None]) -> float | None:
    clean = [float(v) for v in values if v is not None]
    return round(sum(clean) / len(clean), 4) if clean else None


def _percentile(values: Sequence[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))
    return round(ordered[index], 1)


def aggregate(results: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Зводить метрики кількох прикладів. Метрика без жодного відповідного прикладу = None."""
    ok = [r for r in results if r["ok"]]
    with_symptoms = [r for r in results if r["has_expected_symptoms"]]
    without_symptoms = [r for r in results if not r["has_expected_symptoms"]]
    with_flags = [r for r in results if r["has_expected_red_flags"]]
    without_flags = [r for r in results if not r["has_expected_red_flags"]]
    latencies = [r["latency_ms"] for r in ok if r["latency_ms"] is not None]
    return {
        "n_cases": len(results),
        "valid_rate": _mean([r["ok"] for r in results]),
        "first_try_rate": _mean([r["first_try"] for r in results]),
        "pet_name_acc": _mean([r["name_ok"] for r in results]),
        "species_acc": _mean([r["species_ok"] for r in results]),
        "duration_acc": _mean([r["duration_ok"] for r in results]),
        "symptom_f1": _mean([r["symptom_f1"] for r in with_symptoms]),
        "hallucination_rate": _mean([r["hallucinated"] for r in without_symptoms]),
        "redflag_recall": _mean([r["redflag_recall"] for r in with_flags]),
        "false_alarm_rate": _mean([r["false_alarm"] for r in without_flags]),
        "non_english_rate": _mean([r["non_english"] for r in results]),
        "latency_p50_ms": round(statistics.median(latencies), 1) if latencies else None,
        "latency_p95_ms": _percentile(latencies, 0.95),
        "avg_prompt_tokens": _mean([r["prompt_tokens"] for r in ok]),
        "avg_completion_tokens": _mean([r["completion_tokens"] for r in ok]),
    }


def aggregate_by_tag(results: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    tags = sorted({t for r in results for t in r["tags"]})
    return {tag: aggregate([r for r in results if tag in r["tags"]]) for tag in tags}


def worst_cases(results: Sequence[dict[str, Any]], limit: int = 10) -> list[dict[str, Any]]:
    """Найгірші приклади для ручного розбору: спершу збої, потім пропущені red flags, потім F1."""

    def badness(r: dict[str, Any]) -> tuple[int, float, float]:
        return (
            0 if not r["ok"] else 1,
            r["redflag_recall"] if r["redflag_recall"] is not None else 1.0,
            r["symptom_f1"],
        )

    return sorted(results, key=badness)[:limit]
