from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.visit import Symptom


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))


Terms = Annotated[list[Symptom], Field(max_length=20), AfterValidator(_unique)]

MessageText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)
]


class IntakeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: MessageText


class VisitDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pet_name: str | None = Field(default=None, max_length=100)
    species: str | None = Field(default=None, max_length=50)
    symptoms: Terms = Field(default_factory=list)
    duration_days: int | None = Field(default=None, ge=0, le=3650)
    severity_hint: Literal["mild", "moderate", "severe", "unknown"] = "unknown"
    red_flags: Terms = Field(default_factory=list)


class IntakeMeta(BaseModel):
    model: str
    prompt_version: str
    prompt_tokens: int | None
    completion_tokens: int | None
    latency_ms: float
    attempts: int
    cached: bool


class IntakeResponse(BaseModel):
    draft: VisitDraft
    meta: IntakeMeta
