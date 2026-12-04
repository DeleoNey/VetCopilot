from fastapi import APIRouter, Path, Query

from app.api.dependencies import CurrentVet, CursorPaginationDep, VisitServiceDep
from app.schemas.common import CursorPage
from app.schemas.visit import VisitCreate, VisitOut, VisitUpdate

router = APIRouter(prefix="/visits", tags=["visits"])


@router.post("", response_model=VisitOut, status_code=201)
async def create_visit(data: VisitCreate, service: VisitServiceDep, vet: CurrentVet):
    return await service.create_visit(data, vet)


@router.get("", response_model=CursorPage[VisitOut])
async def list_visits(
    pagination: CursorPaginationDep,
    service: VisitServiceDep,
    pet_id: int | None = Query(None, gt=0),
):
    items, next_cursor = await service.list_visits(pagination.limit, pagination.cursor, pet_id)
    return {"items": items, "limit": pagination.limit, "next_cursor": next_cursor}


@router.get("/{visit_id}", response_model=VisitOut)
async def get_visit(service: VisitServiceDep, visit_id: int = Path(gt=0)):
    return await service.get_visit(visit_id)


@router.patch("/{visit_id}", response_model=VisitOut)
async def update_visit(data: VisitUpdate, service: VisitServiceDep, visit_id: int = Path(gt=0)):
    return await service.update_visit(visit_id, data)


@router.delete("/{visit_id}", status_code=204)
async def delete_visit(service: VisitServiceDep, visit_id: int = Path(gt=0)):
    await service.delete_visit(visit_id)
