from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.models.pet import Pet


class PetRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_with_owner(self, pet_id: int) -> Pet | None:
        stmt = select(Pet).where(Pet.id == pet_id).options(joinedload(Pet.owner))
        return (await self.session.execute(stmt)).scalar_one_or_none()
