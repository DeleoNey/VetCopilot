from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from app.ai.intake import IntakeService
from app.ai.llm.base import LLMClient
from app.rag.retriever import Searcher


@dataclass(frozen=True)
class PetInfo:
    name: str
    species: str


PetLookup = Callable[[int], Awaitable[PetInfo | None]]
HistoryLookup = Callable[[int], Awaitable[list[str]]]


@dataclass(frozen=True)
class TriageDeps:
    intake: IntakeService
    llm: LLMClient
    retriever: Searcher
    find_pet: PetLookup
    pet_history: HistoryLookup
    token_budget: int = 6000
    confidence_threshold: float = 0.6
    guideline_count: int = 3
