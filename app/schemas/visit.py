from datetime import UTC, datetime
from typing import Annotated

from pydantic import (
    AfterValidator,
    AliasPath,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)


def _not_in_future(v: datetime) -> datetime:
    if v > datetime.now(UTC):
        raise ValueError("visit_date cannot be in the future")
    return v


def _dedupe(v: list[str]) -> list[str]:
    return list(dict.fromkeys(v))


VisitDate = Annotated[AwareDatetime, AfterValidator(_not_in_future)]
Symptom = Annotated[
    str, StringConstraints(strip_whitespace=True, to_lower=True, min_length=1, max_length=100)
]
Symptoms = Annotated[list[Symptom], Field(min_length=1), AfterValidator(_dedupe)]


class VisitCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pet_id: int = Field(gt=0)
    symptoms: Symptoms
    visit_date: VisitDate
    notes: str | None = Field(default=None, max_length=2000)


class VisitUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    visit_date: VisitDate | None = None
    symptoms: Symptoms | None = None
    notes: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def cehck_patch(self):
        if not self.model_fields_set:
            raise ValueError("no fields to update")
        for name in ("visit_date", "symptoms"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class VisitOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, validate_by_name=True, validate_by_alias=True)
    id: int
    pet_id: int
    vet_name: str = Field(validation_alias=AliasPath("vet", "name"))
    visit_date: datetime
    symptoms: list[str]
    notes: str | None
    created_at: datetime

    @field_validator("symptoms", mode="before")
    @classmethod
    def symptoms_to_names(cls, v):
        return [s if isinstance(s, str) else s.name for s in v]
