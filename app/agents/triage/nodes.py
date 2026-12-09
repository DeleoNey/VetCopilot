import json
import logging
from typing import Any

from langgraph.types import interrupt
from pydantic import ValidationError

from app.agents.triage.deps import TriageDeps
from app.agents.triage.safety import looks_like_injection, scan_red_flags
from app.agents.triage.schemas import (
    LEVEL_RANK,
    Assessment,
    Citation,
    TriageResult,
    TriageState,
)
from app.ai.json_utils import extract_json
from app.ai.llm.base import LLMError, LLMMessage
from app.ai.prompts import load_prompt
from app.core.exceptions import LLMUnavailableError, PetNotFoundError

logger = logging.getLogger(__name__)

PROMPT_VERSION = "triage_v1"
MAX_CREDIBLE_RED_FLAGS = 4
MAX_ASSESS_ATTEMPTS = 2
SAFE_FALLBACK = Assessment(
    level="urgent",
    reasons=["Automatic assessment failed; a veterinarian must review this case."],
    citations=[],
    confidence=0.0,
)


def level_floor(red_flags: list[str]) -> str:
    return "urgent" if red_flags else "routine"


def max_level(a: str, b: str) -> str:
    return a if LEVEL_RANK[a] >= LEVEL_RANK[b] else b


class TriageNodes:
    def __init__(self, deps: TriageDeps) -> None:
        self.deps = deps
        self._system_prompt = load_prompt(PROMPT_VERSION)

    async def parse_intake(self, state: TriageState) -> dict[str, Any]:
        response = await self.deps.intake.extract(state["text"])
        used = (response.meta.prompt_tokens or 0) + (response.meta.completion_tokens or 0)
        draft = response.draft.model_dump()
        suspicious = len(draft["red_flags"]) > MAX_CREDIBLE_RED_FLAGS
        if suspicious:
            logger.warning("red flags look copied from the prompt; ignoring them")
            draft["red_flags"] = []
        draft["red_flags"] = list(
            dict.fromkeys([*draft["red_flags"], *scan_red_flags(state["text"])])
        )
        return {
            "draft": draft,
            "red_flags_suspicious": suspicious,
            "injection_suspected": looks_like_injection(state["text"]),
            "tokens_used": state.get("tokens_used", 0) + used,
        }

    async def resolve_pet(self, state: TriageState) -> dict[str, Any]:
        pet_id = state.get("pet_id")
        if pet_id is None:
            return {"pet": None}
        pet = await self.deps.find_pet(pet_id)
        if pet is None:
            raise PetNotFoundError()
        return {"pet": {"id": pet_id, "name": pet.name, "species": pet.species}}

    async def fetch_history(self, state: TriageState) -> dict[str, Any]:
        pet = state.get("pet")
        if pet is None:
            return {"history": []}
        return {"history": await self.deps.pet_history(pet["id"])}

    async def retrieve_guidelines(self, state: TriageState) -> dict[str, Any]:
        draft = state["draft"]
        terms = [*draft["red_flags"], *draft["symptoms"]]
        if not terms:
            return {"guidelines": []}
        hits = await self.deps.retriever.search(", ".join(terms), k=self.deps.guideline_count)
        return {
            "guidelines": [
                {
                    "doc_id": h.chunk.doc_id,
                    "title": h.chunk.title,
                    "heading": h.chunk.heading,
                    "chunk_no": h.chunk.chunk_no,
                    "text": h.chunk.text,
                }
                for h in hits
            ]
        }

    def _case_message(self, state: TriageState) -> str:
        draft = state["draft"]
        payload = {
            "case": {
                "symptoms": draft["symptoms"],
                "red_flags": draft["red_flags"],
                "duration_days": draft["duration_days"],
                "severity_hint": draft["severity_hint"],
            },
            "pet": state.get("pet"),
            "history": state.get("history", []),
            "guidelines": [
                {"number": i, "source": f"{g['title']} / {g['heading']}", "text": g["text"]}
                for i, g in enumerate(state.get("guidelines", []), start=1)
            ],
        }
        return json.dumps(payload, ensure_ascii=False)

    async def assess(self, state: TriageState) -> dict[str, Any]:
        used = state.get("tokens_used", 0)
        guidelines = state.get("guidelines", [])
        messages = [
            LLMMessage("system", self._system_prompt),
            LLMMessage("user", self._case_message(state)),
        ]
        assessment = SAFE_FALLBACK
        for _ in range(MAX_ASSESS_ATTEMPTS):
            if used >= self.deps.token_budget:
                logger.warning("triage token budget exhausted")
                break
            try:
                reply = await self.deps.llm.complete(
                    messages, json_schema=Assessment.model_json_schema(), temperature=0.0
                )
            except LLMError as exc:
                raise LLMUnavailableError() from exc
            used += (reply.prompt_tokens or 0) + (reply.completion_tokens or 0)
            try:
                assessment = Assessment.model_validate(extract_json(reply.text))
                break
            except (ValueError, ValidationError) as exc:
                assessment = SAFE_FALLBACK
                messages = [
                    *messages,
                    LLMMessage("assistant", reply.text),
                    LLMMessage("user", f"Invalid output: {exc}. Return corrected JSON only."),
                ]

        level = max_level(assessment.level, level_floor(state["draft"]["red_flags"]))
        valid = [n for n in dict.fromkeys(assessment.citations) if 1 <= n <= len(guidelines)]
        confidence = assessment.confidence
        if assessment.citations and not valid:
            confidence = min(confidence, 0.5)
        needs_review = (
            level == "urgent"
            or confidence < self.deps.confidence_threshold
            or state.get("red_flags_suspicious", False)
            or state.get("injection_suspected", False)
        )
        return {
            "assessment": {
                "level": level,
                "reasons": assessment.reasons,
                "citations": valid,
                "confidence": confidence,
            },
            "needs_review": needs_review,
            "tokens_used": used,
        }

    async def human_review(self, state: TriageState) -> dict[str, Any]:
        decision = interrupt(
            {
                "assessment": state["assessment"],
                "draft": state["draft"],
                "guidelines": state.get("guidelines", []),
            }
        )
        return {"review": decision}

    async def finalize(self, state: TriageState) -> dict[str, Any]:
        assessment = state["assessment"]
        review = state.get("review")
        level = assessment["level"]
        note = None
        if review:
            override = review.get("level")
            if override in LEVEL_RANK:
                level = override
            note = review.get("note")
        guidelines = state.get("guidelines", [])
        citations = [
            Citation(
                doc_id=guidelines[n - 1]["doc_id"],
                title=guidelines[n - 1]["title"],
                heading=guidelines[n - 1]["heading"],
                chunk_no=guidelines[n - 1]["chunk_no"],
            )
            for n in assessment["citations"]
        ]
        result = TriageResult(
            level=level,
            reasons=assessment["reasons"],
            red_flags=state["draft"]["red_flags"],
            citations=citations,
            confidence=assessment["confidence"],
            needs_human_review=state.get("needs_review", False),
            reviewed=review is not None,
            reviewer_note=note,
        )
        return {"result": result.model_dump()}


def route_after_assess(state: TriageState) -> str:
    return "human_review" if state.get("needs_review") else "finalize"
