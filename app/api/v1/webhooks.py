from fastapi import APIRouter, Header, Request, status

from app.api.dependencies import WebhookServiceDep
from app.schemas.ai import WebhookAccepted

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post("/messages", response_model=WebhookAccepted, status_code=status.HTTP_202_ACCEPTED)
async def receive_message(
    request: Request,
    service: WebhookServiceDep,
    x_timestamp: str | None = Header(default=None),
    x_signature: str | None = Header(default=None),
):
    return await service.receive_message(await request.body(), x_timestamp, x_signature)
