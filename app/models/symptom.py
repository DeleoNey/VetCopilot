from typing import TYPE_CHECKING

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.visit import visit_symptoms

if TYPE_CHECKING:
    from app.models.visit import Visit


class Symptom(Base):
    __tablename__ = "symptoms"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)

    visits: Mapped[list[Visit]] = relationship(
        secondary=visit_symptoms, back_populates="symptoms", lazy="raise"
    )
