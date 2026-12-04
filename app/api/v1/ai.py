from fastapi import APIRouter

from app.api.dependencies import CurrentVet, IntakeServiceDep
from app.schemas.ai import IntakeRequest, IntakeResponse

router = APIRouter(prefix="/ai", tags=["ai"])


@router.post("/intake", response_model=IntakeResponse)
async def intake(data: IntakeRequest, service: IntakeServiceDep, vet: CurrentVet):
    return await service.extract(data.text)
