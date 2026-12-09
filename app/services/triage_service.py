import logging
import uuid

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Command
from pymongo.errors import PyMongoError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.triage.deps import PetInfo, TriageDeps
from app.agents.triage.graph import build_triage_graph, run_config
from app.ai.intake import IntakeService
from app.ai.llm.base import LLMClient
from app.core.exceptions import (
    SearchUnavailableError,
    TriageNotAwaitingReviewError,
    TriageNotFoundError,
)
from app.core.usage_limits import UsageLimiter
from app.events.publisher import (
    TRIAGE_COMPLETED,
    EventPublisher,
    NoOpEventPublisher,
    publish_safely,
    triage_completed_detail,
)
from app.rag.embeddings import EmbeddingError
from app.rag.retriever import Searcher
from app.repositories.pet_repo import PetRepository
from app.repositories.visit_repo import VisitRepository
from app.schemas.ai import PendingReview, TriageResponse, TriageResultOut
from app.worker.notifier import CompletionNotifier

logger = logging.getLogger(__name__)

HISTORY_DAYS = 90


class TriageService:
    def __init__(
        self,
        session: AsyncSession,
        intake: IntakeService,
        llm: LLMClient,
        retriever: Searcher,
        checkpointer: BaseCheckpointSaver,
        notifier: CompletionNotifier | None = None,
        events: EventPublisher | None = None,
        limiter: UsageLimiter | None = None,
    ) -> None:
        self.session = session
        self.intake = intake
        self.llm = llm
        self.retriever = retriever
        self.checkpointer = checkpointer
        self.notifier = notifier
        self.events = events or NoOpEventPublisher()
        self.limiter = limiter

    async def _find_pet(self, pet_id: int) -> PetInfo | None:
        pet = await PetRepository(self.session).get_with_owner(pet_id)
        return PetInfo(pet.name, pet.species) if pet else None

    async def _history(self, pet_id: int) -> list[str]:
        visits = await VisitRepository(self.session).list_for_pet_since(pet_id, HISTORY_DAYS)
        return [f"{v.visit_date:%Y-%m-%d}: {', '.join(s.name for s in v.symptoms)}" for v in visits]

    def _graph(self):
        deps = TriageDeps(
            intake=self.intake,
            llm=self.llm,
            retriever=self.retriever,
            find_pet=self._find_pet,
            pet_history=self._history,
        )
        return build_triage_graph(deps, self.checkpointer)

    async def start(self, vet_id: int, text: str, pet_id: int | None) -> TriageResponse:
        triage_id = uuid.uuid4()
        graph = self._graph()
        try:
            await graph.ainvoke(
                {"text": text, "pet_id": pet_id, "vet_id": vet_id}, run_config(str(triage_id))
            )
        except (EmbeddingError, PyMongoError) as exc:
            logger.warning("triage retrieval failed", extra={"error": type(exc).__name__})
            raise SearchUnavailableError() from exc
        if self.limiter is not None:
            snapshot = await graph.aget_state(run_config(str(triage_id)))
            await self.limiter.record_tokens(vet_id, snapshot.values.get("tokens_used", 0))
        return await self._finish(graph, triage_id, vet_id)

    async def get(self, vet_id: int, triage_id: uuid.UUID) -> TriageResponse:
        graph = self._graph()
        await self._owned_snapshot(graph, vet_id, triage_id)
        return await self._response(graph, triage_id)

    async def review(
        self, vet_id: int, triage_id: uuid.UUID, level: str | None, note: str | None
    ) -> TriageResponse:
        graph = self._graph()
        snapshot = await self._owned_snapshot(graph, vet_id, triage_id)
        if snapshot.next != ("human_review",):
            raise TriageNotAwaitingReviewError()
        decision = {"level": level, "note": note, "reviewer_id": vet_id}
        await graph.ainvoke(Command(resume=decision), run_config(str(triage_id)))
        return await self._finish(graph, triage_id, vet_id)

    async def _finish(self, graph, triage_id: uuid.UUID, vet_id: int) -> TriageResponse:
        response = await self._response(graph, triage_id)
        if response.status == "completed":
            await publish_safely(
                self.events,
                TRIAGE_COMPLETED,
                triage_completed_detail(str(triage_id), vet_id, response.result.model_dump()),
            )
        if response.status == "completed" and self.notifier is not None:
            try:
                await self.notifier.triage_completed(triage_id, response.result.model_dump())
            except Exception:
                logger.exception("triage notification failed", extra={"triage_id": str(triage_id)})
        return response

    async def _owned_snapshot(self, graph, vet_id: int, triage_id: uuid.UUID):
        snapshot = await graph.aget_state(run_config(str(triage_id)))
        if not snapshot.values or snapshot.values.get("vet_id") != vet_id:
            raise TriageNotFoundError()
        return snapshot

    async def _response(self, graph, triage_id: uuid.UUID) -> TriageResponse:
        snapshot = await graph.aget_state(run_config(str(triage_id)))
        values = snapshot.values
        if snapshot.next:
            assessment = values["assessment"]
            return TriageResponse(
                triage_id=triage_id,
                status="awaiting_review",
                pending=PendingReview(
                    level=assessment["level"],
                    reasons=assessment["reasons"],
                    red_flags=values["draft"]["red_flags"],
                    confidence=assessment["confidence"],
                ),
            )
        return TriageResponse(
            triage_id=triage_id,
            status="completed",
            result=TriageResultOut(**values["result"]),
        )
