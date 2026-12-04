from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Column, DateTime, ForeignKey, Index, Table, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.pet import Pet
    from app.models.symptom import Symptom
    from app.models.user import User


visit_symptoms = Table(
    "visit_symptoms",
    Base.metadata,
    Column("visit_id", ForeignKey("visits.id", ondelete="CASCADE"), primary_key=True),
    Column("symptom_id", ForeignKey("symptoms.id", ondelete="RESTRICT"), primary_key=True),
)


class Visit(Base):
    __tablename__ = "visits"
    __table_args__ = (Index("ix_visits_pet_id_visit_date", "pet_id", "visit_date"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    pet_id: Mapped[int] = mapped_column(ForeignKey("pets.id", ondelete="RESTRICT"))
    vet_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    visit_date: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    pet: Mapped[Pet] = relationship(back_populates="visits", lazy="raise")
    vet: Mapped[User] = relationship(lazy="raise")
    symptoms: Mapped[list[Symptom]] = relationship(
        secondary=visit_symptoms, back_populates="visits", lazy="raise"
    )
