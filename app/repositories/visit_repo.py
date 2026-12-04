from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.models.symptom import Symptom
from app.models.visit import Visit

# колекція -> selectinload (другий запит WHERE ... IN), багато-до-одного -> joinedload (JOIN)
_EAGER = (selectinload(Visit.symptoms), joinedload(Visit.vet))


class VisitRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, visit_id: int) -> Visit | None:
        stmt = (
            select(Visit)
            .where(Visit.id == visit_id)
            .options(*_EAGER)
            .execution_options(populate_existing=True)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_for_pet_since(self, pet_id: int, days: int = 90) -> list[Visit]:
        since = datetime.now(UTC) - timedelta(days=days)
        stmt = (
            select(Visit)
            .where(Visit.pet_id == pet_id, Visit.visit_date >= since)
            .order_by(Visit.visit_date.desc(), Visit.id.desc())
            .options(*_EAGER)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_page(
        self, limit: int, pet_id: int | None = None, after: tuple[datetime, int] | None = None
    ) -> list[Visit]:
        stmt = select(Visit)
        if pet_id is not None:
            stmt = stmt.where(Visit.pet_id == pet_id)
        if after is not None:
            after_date, after_id = after
            stmt = stmt.where(
                or_(
                    Visit.visit_date < after_date,
                    and_(Visit.visit_date == after_date, Visit.id < after_id),
                )
            )
        stmt = stmt.order_by(Visit.visit_date.desc(), Visit.id.desc()).limit(limit).options(*_EAGER)
        return list((await self.session.execute(stmt)).scalars().all())

    async def add(
        self,
        pet_id: int,
        vet_id: int,
        visit_date: datetime,
        notes: str | None,
        symptoms: list[Symptom],
    ) -> Visit:
        visit = Visit(
            pet_id=pet_id, vet_id=vet_id, visit_date=visit_date, notes=notes, symptoms=symptoms
        )
        self.session.add(visit)
        await self.session.flush()
        return visit

    async def delete(self, visit: Visit) -> None:
        await self.session.delete(visit)
        await self.session.flush()
