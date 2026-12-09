import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import PetNotFoundError, SubscriptionExpiredError, VisitNotFoundError
from app.core.pagination import decode_cursor, encode_cursor
from app.events.publisher import (
    VISIT_CREATED,
    EventPublisher,
    NoOpEventPublisher,
    publish_safely,
    visit_created_detail,
)
from app.models.user import User
from app.models.visit import Visit
from app.repositories.pet_repo import PetRepository
from app.repositories.symptom_repo import SymptomRepository
from app.repositories.visit_repo import VisitRepository
from app.schemas.visit import VisitCreate, VisitUpdate

logger = logging.getLogger(__name__)


class VisitService:
    def __init__(
        self,
        session: AsyncSession,
        visits: VisitRepository,
        pets: PetRepository,
        symptoms: SymptomRepository,
        events: EventPublisher | None = None,
    ) -> None:
        self.session = session
        self.visits = visits
        self.pets = pets
        self.symptoms = symptoms
        self.events = events or NoOpEventPublisher()

    async def get_visit(self, visit_id: int) -> Visit:
        visit = await self.visits.get(visit_id)
        if visit is None:
            raise VisitNotFoundError()
        return visit

    async def list_visits(self, limit: int, cursor: str | None, pet_id: int | None = None):
        after = decode_cursor(cursor) if cursor else None
        rows = await self.visits.list_page(limit + 1, pet_id, after)
        items = rows[:limit]
        next_cursor = None
        if len(rows) > limit:
            last = items[-1]
            next_cursor = encode_cursor(last.visit_date, last.id)
        return items, next_cursor

    async def create_visit(self, data: VisitCreate, vet: User) -> Visit:
        pet = await self.pets.get_with_owner(data.pet_id)
        if pet is None:
            raise PetNotFoundError()
        if not pet.owner.subscription_active:
            raise SubscriptionExpiredError()

        symptoms = await self.symptoms.get_or_create_many(data.symptoms)
        visit = await self.visits.add(
            pet_id=pet.id,
            vet_id=vet.id,
            visit_date=data.visit_date,
            notes=data.notes,
            symptoms=symptoms,
        )
        await self.session.commit()
        logger.info("visit created", extra={"visit_id": visit.id, "pet_id": pet.id})
        await publish_safely(
            self.events, VISIT_CREATED, visit_created_detail(visit.id, pet.id, vet.id)
        )
        return await self.get_visit(visit.id)

    async def update_visit(self, visit_id: int, data: VisitUpdate) -> Visit:
        visit = await self.get_visit(visit_id)
        changes = data.model_dump(exclude_unset=True)
        if "symptoms" in changes:
            visit.symptoms = await self.symptoms.get_or_create_many(changes.pop("symptoms"))
        for field, value in changes.items():
            setattr(visit, field, value)
        await self.session.commit()
        return await self.get_visit(visit_id)

    async def delete_visit(self, visit_id: int) -> None:
        visit = await self.get_visit(visit_id)
        await self.visits.delete(visit)
        await self.session.commit()
