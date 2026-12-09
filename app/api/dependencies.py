from collections.abc import AsyncGenerator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Query, Request
from fastapi.security import OAuth2PasswordBearer
from langgraph.checkpoint.base import BaseCheckpointSaver
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.intake import IntakeService
from app.ai.llm.base import LLMClient
from app.ai.llm.openai_client import OpenAICompatibleClient
from app.core.config import settings
from app.core.exceptions import InactiveUserError, InvalidCredentialsError
from app.core.security import decode_access_token
from app.core.usage_limits import UsageLimiter
from app.db.session import SessionLocal
from app.events.publisher import EventBridgePublisher, EventPublisher, NoOpEventPublisher
from app.models.user import User
from app.rag.embeddings import OpenAICompatibleEmbedder
from app.rag.mongo_store import MongoChunkStore
from app.rag.retriever import Retriever
from app.repositories.ai_job_repo import AIJobRepository
from app.repositories.pet_repo import PetRepository
from app.repositories.symptom_repo import SymptomRepository
from app.repositories.user_repo import UserRepository
from app.repositories.visit_repo import VisitRepository
from app.services.ai_job_service import AIJobService
from app.services.search_service import SearchService
from app.services.triage_service import TriageService
from app.services.user_service import UserService
from app.services.visit_service import VisitService
from app.services.webhook_service import WebhookService
from app.webhooks.outbound import DeliveryLog
from app.webhooks.store import DynamoDeliveryLog, DynamoEventStore, EventStore
from app.webhooks.tables import make_client
from app.worker.notifier import CeleryCompletionNotifier, CompletionNotifier
from app.worker.queue import CeleryJobQueue, JobQueue


async def get_db() -> AsyncGenerator[AsyncSession]:
    async with SessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


DbSession = Annotated[AsyncSession, Depends(get_db)]

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token")


def get_user_repo(db: DbSession) -> UserRepository:
    return UserRepository(db)


def get_user_service(
    db: DbSession, users: Annotated[UserRepository, Depends(get_user_repo)]
) -> UserService:
    return UserService(db, users)


async def get_current_vet(
    token: Annotated[str, Depends(oauth2_scheme)],
    users: Annotated[UserRepository, Depends(get_user_repo)],
) -> User:
    user_id = decode_access_token(token)
    user = await users.get_by_id(user_id)
    if user is None:
        raise InvalidCredentialsError()
    if not user.is_active:
        raise InactiveUserError()
    return user


CurrentVet = Annotated[User, Depends(get_current_vet)]


class CursorPagination:
    def __init__(self, limit: int = Query(10, ge=1, le=100), cursor: str | None = Query(None)):
        self.limit = limit
        self.cursor = cursor


CursorPaginationDep = Annotated[CursorPagination, Depends()]


def get_visit_repo(db: DbSession) -> VisitRepository:
    return VisitRepository(db)


def get_pet_repo(db: DbSession) -> PetRepository:
    return PetRepository(db)


def get_symptom_repo(db: DbSession) -> SymptomRepository:
    return SymptomRepository(db)


@lru_cache
def get_event_publisher() -> EventPublisher:
    if not settings.event_bus_name:
        return NoOpEventPublisher()
    import boto3

    kwargs = {"region_name": settings.aws_region}
    if settings.eventbridge_endpoint:
        kwargs["endpoint_url"] = settings.eventbridge_endpoint
    return EventBridgePublisher(boto3.client("events", **kwargs), settings.event_bus_name)


def get_visit_service(
    db: DbSession,
    visits: Annotated[VisitRepository, Depends(get_visit_repo)],
    pets: Annotated[PetRepository, Depends(get_pet_repo)],
    symptoms: Annotated[SymptomRepository, Depends(get_symptom_repo)],
    events: Annotated[EventPublisher, Depends(get_event_publisher)],
) -> VisitService:
    return VisitService(db, visits, pets, symptoms, events)


VisitServiceDep = Annotated[VisitService, Depends(get_visit_service)]

UserServiceDep = Annotated[UserService, Depends(get_user_service)]


@lru_cache
def get_llm_client() -> LLMClient:
    return OpenAICompatibleClient(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model=settings.llm_model,
        timeout=settings.llm_timeout_seconds,
    )


@lru_cache
def get_intake_service() -> IntakeService:
    return IntakeService(get_llm_client(), prompt_version=settings.intake_prompt_version)


IntakeServiceDep = Annotated[IntakeService, Depends(get_intake_service)]


@lru_cache
def get_job_queue() -> JobQueue:
    return CeleryJobQueue()


def get_ai_job_service(
    db: DbSession, queue: Annotated[JobQueue, Depends(get_job_queue)]
) -> AIJobService:
    return AIJobService(db, AIJobRepository(db), queue)


AIJobServiceDep = Annotated[AIJobService, Depends(get_ai_job_service)]


@lru_cache
def get_search_service() -> SearchService:
    embedder = OpenAICompatibleEmbedder(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model=settings.embedding_model,
        timeout=settings.llm_timeout_seconds,
    )
    store = MongoChunkStore.from_url(settings.mongo_url, settings.mongo_db)
    return SearchService(Retriever(embedder, store))


SearchServiceDep = Annotated[SearchService, Depends(get_search_service)]


def get_checkpointer(request: Request) -> BaseCheckpointSaver:
    return request.app.state.checkpointer


@lru_cache
def get_event_store() -> EventStore:
    client = make_client(settings.aws_region, settings.dynamodb_endpoint)
    return DynamoEventStore(client, settings.webhook_events_table)


def get_webhook_service(
    jobs: Annotated[AIJobService, Depends(get_ai_job_service)],
    events: Annotated[EventStore, Depends(get_event_store)],
    users: Annotated[UserRepository, Depends(get_user_repo)],
) -> WebhookService:
    return WebhookService(settings.webhook_secret, events, jobs, users)


WebhookServiceDep = Annotated[WebhookService, Depends(get_webhook_service)]


@lru_cache
def get_usage_limiter() -> UsageLimiter:
    redis = Redis.from_url(settings.redis_url)
    return UsageLimiter(redis, settings.ai_rate_limit_per_minute, settings.ai_daily_token_quota)


async def enforce_ai_limits(
    vet: CurrentVet, limiter: Annotated[UsageLimiter, Depends(get_usage_limiter)]
) -> None:
    await limiter.check_rate(vet.id)
    await limiter.check_quota(vet.id)


AIGuard = Annotated[None, Depends(enforce_ai_limits)]
UsageLimiterDep = Annotated[UsageLimiter, Depends(get_usage_limiter)]


def get_completion_notifier() -> CompletionNotifier | None:
    if not settings.crm_webhook_url:
        return None
    return CeleryCompletionNotifier()


@lru_cache
def get_delivery_log() -> DeliveryLog:
    client = make_client(settings.aws_region, settings.dynamodb_endpoint)
    return DynamoDeliveryLog(client, settings.webhook_deliveries_table)


def get_triage_service(
    db: DbSession,
    intake: Annotated[IntakeService, Depends(get_intake_service)],
    llm: Annotated[LLMClient, Depends(get_llm_client)],
    search: Annotated[SearchService, Depends(get_search_service)],
    checkpointer: Annotated[BaseCheckpointSaver, Depends(get_checkpointer)],
    notifier: Annotated[CompletionNotifier | None, Depends(get_completion_notifier)],
    events: Annotated[EventPublisher, Depends(get_event_publisher)],
    limiter: Annotated[UsageLimiter, Depends(get_usage_limiter)],
) -> TriageService:
    return TriageService(db, intake, llm, search.retriever, checkpointer, notifier, events, limiter)


TriageServiceDep = Annotated[TriageService, Depends(get_triage_service)]
