from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.symptom import Symptom


class SymptomRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_or_create_many(self, names: list[str]) -> list[Symptom]:
        result = await self.session.execute(select(Symptom).where(Symptom.name.in_(names)))
        by_name = {s.name: s for s in result.scalars()}
        symptoms = []
        for name in names:
            if name not in by_name:
                by_name[name] = Symptom(name=name)
                self.session.add(by_name[name])
            symptoms.append(by_name[name])
        await self.session.flush()
        return symptoms
