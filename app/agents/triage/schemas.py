from typing import Annotated, Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Level = Literal["urgent", "soon", "routine"]
LEVEL_RANK: dict[str, int] = {"routine": 0, "soon": 1, "urgent": 2}

Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class Assessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: Level
    reasons: list[Reason] = Field(min_length=1, max_length=5)
    citations: list[int] = Field(default_factory=list, max_length=5)
    confidence: float = Field(ge=0.0, le=1.0)


class Citation(BaseModel):
    doc_id: str
    title: str
    heading: str
    chunk_no: int


class TriageResult(BaseModel):
    level: Level
    reasons: list[str]
    red_flags: list[str]
    citations: list[Citation]
    confidence: float
    needs_human_review: bool
    reviewed: bool = False
    reviewer_note: str | None = None


class TriageState(TypedDict, total=False):
    text: str
    vet_id: int
    pet_id: int | None
    draft: dict
    red_flags_suspicious: bool
    injection_suspected: bool
    pet: dict | None
    history: list[str]
    guidelines: list[dict]
    assessment: dict
    needs_review: bool
    review: dict | None
    tokens_used: int
    result: dict
