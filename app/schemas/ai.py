import uuid
from datetime import datetime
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


class JobCreated(BaseModel):
    job_id: uuid.UUID
    status: str


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    job_id: uuid.UUID = Field(validation_alias="id")
    status: str
    result: IntakeResponse | None = None
    error: str | None = None
    attempts: int
    created_at: datetime
    finished_at: datetime | None = None


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    k: int = Field(default=3, ge=1, le=10)
    mode: Literal["hybrid", "vector", "keyword"] = "hybrid"


class SearchResult(BaseModel):
    doc_id: str
    title: str
    heading: str
    chunk_no: int
    version: str
    text: str
    score: float


class SearchResponse(BaseModel):
    query: str
    results: list[SearchResult]


class TriageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: MessageText
    pet_id: int | None = Field(default=None, gt=0)


class TriageReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: Literal["urgent", "soon", "routine"] | None = None
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None


class TriageCitation(BaseModel):
    doc_id: str
    title: str
    heading: str
    chunk_no: int


class TriageResultOut(BaseModel):
    level: Literal["urgent", "soon", "routine"]
    reasons: list[str]
    red_flags: list[str]
    citations: list[TriageCitation]
    confidence: float
    needs_human_review: bool
    reviewed: bool
    reviewer_note: str | None = None


class PendingReview(BaseModel):
    level: Literal["urgent", "soon", "routine"]
    reasons: list[str]
    red_flags: list[str]
    confidence: float


class TriageResponse(BaseModel):
    triage_id: uuid.UUID
    status: Literal["completed", "awaiting_review"]
    result: TriageResultOut | None = None
    pending: PendingReview | None = None


class WebhookMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: Annotated[str, StringConstraints(min_length=1, max_length=128, pattern=r"^[\w.:-]+$")]
    vet_id: int = Field(gt=0)
    text: MessageText


class WebhookAccepted(BaseModel):
    event_id: str
    job_id: uuid.UUID | None
    duplicate: bool
