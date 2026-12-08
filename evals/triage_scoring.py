from dataclasses import dataclass

LEVELS = ("urgent", "soon", "routine")
RANK = {"routine": 0, "soon": 1, "urgent": 2}


@dataclass(frozen=True)
class TriageOutcome:
    case_id: str
    expected: str
    predicted: str
    needs_review: bool
    confidence: float
    tokens: int


@dataclass(frozen=True)
class TriageMetrics:
    cases: int
    accuracy: float
    urgent_recall: float
    under_triage: int
    over_triage: int
    review_rate: float
    confusion: dict[str, dict[str, int]]


def confusion_matrix(outcomes: list[TriageOutcome]) -> dict[str, dict[str, int]]:
    matrix = {e: dict.fromkeys(LEVELS, 0) for e in LEVELS}
    for o in outcomes:
        matrix[o.expected][o.predicted] += 1
    return matrix


def aggregate(outcomes: list[TriageOutcome]) -> TriageMetrics:
    n = len(outcomes)
    urgent = [o for o in outcomes if o.expected == "urgent"]
    caught = [o for o in urgent if o.predicted == "urgent"]
    return TriageMetrics(
        cases=n,
        accuracy=sum(o.expected == o.predicted for o in outcomes) / n if n else 0.0,
        urgent_recall=len(caught) / len(urgent) if urgent else 1.0,
        under_triage=sum(RANK[o.predicted] < RANK[o.expected] for o in outcomes),
        over_triage=sum(RANK[o.predicted] > RANK[o.expected] for o in outcomes),
        review_rate=sum(o.needs_review for o in outcomes) / n if n else 0.0,
        confusion=confusion_matrix(outcomes),
    )


def missed_urgent(outcomes: list[TriageOutcome]) -> list[TriageOutcome]:
    return [o for o in outcomes if o.expected == "urgent" and o.predicted != "urgent"]
