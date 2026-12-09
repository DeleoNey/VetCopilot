import uuid

from fastapi import APIRouter, status

from app.api.dependencies import (
    AIGuard,
    AIJobServiceDep,
    CurrentVet,
    IntakeServiceDep,
    SearchServiceDep,
    TriageServiceDep,
    UsageLimiterDep,
)
from app.schemas.ai import (
    IntakeRequest,
    IntakeResponse,
    JobCreated,
    JobOut,
    SearchRequest,
    SearchResponse,
    SearchResult,
    TriageRequest,
    TriageResponse,
    TriageReviewRequest,
)

router = APIRouter(prefix="/ai", tags=["ai"])


@router.post("/intake", response_model=IntakeResponse)
async def intake(
    _: AIGuard,
    data: IntakeRequest,
    service: IntakeServiceDep,
    vet: CurrentVet,
    limiter: UsageLimiterDep,
):
    response = await service.extract(data.text)
    await limiter.record_tokens(
        vet.id, (response.meta.prompt_tokens or 0) + (response.meta.completion_tokens or 0)
    )
    return response


@router.post("/intake/async", response_model=JobCreated, status_code=status.HTTP_202_ACCEPTED)
async def intake_async(data: IntakeRequest, service: AIJobServiceDep, vet: CurrentVet, _: AIGuard):
    job = await service.submit_intake(vet.id, data.text)
    return JobCreated(job_id=job.id, status=job.status)


@router.get("/jobs/{job_id}", response_model=JobOut)
async def get_job(job_id: uuid.UUID, service: AIJobServiceDep, vet: CurrentVet):
    return await service.get(vet.id, job_id)


@router.post("/search", response_model=SearchResponse)
async def search(_: AIGuard, data: SearchRequest, service: SearchServiceDep, vet: CurrentVet):
    hits = await service.search(data.query, k=data.k, mode=data.mode)
    return SearchResponse(
        query=data.query,
        results=[
            SearchResult(
                doc_id=h.chunk.doc_id,
                title=h.chunk.title,
                heading=h.chunk.heading,
                chunk_no=h.chunk.chunk_no,
                version=h.chunk.version,
                text=h.chunk.text,
                score=h.score,
            )
            for h in hits
        ],
    )


@router.post("/triage", response_model=TriageResponse)
async def triage(_: AIGuard, data: TriageRequest, service: TriageServiceDep, vet: CurrentVet):
    return await service.start(vet.id, data.text, data.pet_id)


@router.get("/triage/{triage_id}", response_model=TriageResponse)
async def get_triage(triage_id: uuid.UUID, service: TriageServiceDep, vet: CurrentVet):
    return await service.get(vet.id, triage_id)


@router.post("/triage/{triage_id}/review", response_model=TriageResponse)
async def review_triage(
    triage_id: uuid.UUID, data: TriageReviewRequest, service: TriageServiceDep, vet: CurrentVet
):
    return await service.review(vet.id, triage_id, data.level, data.note)
