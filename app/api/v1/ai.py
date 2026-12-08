import uuid

from fastapi import APIRouter, status

from app.api.dependencies import AIJobServiceDep, CurrentVet, IntakeServiceDep, SearchServiceDep
from app.schemas.ai import (
    IntakeRequest,
    IntakeResponse,
    JobCreated,
    JobOut,
    SearchRequest,
    SearchResponse,
    SearchResult,
)

router = APIRouter(prefix="/ai", tags=["ai"])


@router.post("/intake", response_model=IntakeResponse)
async def intake(data: IntakeRequest, service: IntakeServiceDep, vet: CurrentVet):
    return await service.extract(data.text)


@router.post("/intake/async", response_model=JobCreated, status_code=status.HTTP_202_ACCEPTED)
async def intake_async(data: IntakeRequest, service: AIJobServiceDep, vet: CurrentVet):
    job = await service.submit_intake(vet.id, data.text)
    return JobCreated(job_id=job.id, status=job.status)


@router.get("/jobs/{job_id}", response_model=JobOut)
async def get_job(job_id: uuid.UUID, service: AIJobServiceDep, vet: CurrentVet):
    return await service.get(vet.id, job_id)


@router.post("/search", response_model=SearchResponse)
async def search(data: SearchRequest, service: SearchServiceDep, vet: CurrentVet):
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
