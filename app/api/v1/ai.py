import uuid

from fastapi import APIRouter, status

from app.api.dependencies import AIJobServiceDep, CurrentVet, IntakeServiceDep
from app.schemas.ai import IntakeRequest, IntakeResponse, JobCreated, JobOut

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
