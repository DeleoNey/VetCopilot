from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class DomainError(Exception):
    message = "Domain Error"

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.message)


class VisitNotFoundError(DomainError):
    message = "Visit not found"


class PetNotFoundError(DomainError):
    message = "Pet not found"


class SubscriptionExpiredError(DomainError):
    message = "Owner subscription is not active"


class UserAlreadyExistsError(DomainError):
    message = "User with this email already exists"


class InvalidCredentialsError(DomainError):
    message = "Could not validate credentials"


class InactiveUserError(DomainError):
    message = "Inactive user"


class InvalidCursorError(DomainError):
    message = "Invalid cursor"


class IntakeExtractionError(DomainError):
    message = "Could not extract valid data from the text"


class LLMUnavailableError(DomainError):
    message = "LLM service unavailable"


class JobNotFoundError(DomainError):
    message = "Job not found"


class QueueUnavailableError(DomainError):
    message = "Job queue unavailable"


class SearchUnavailableError(DomainError):
    message = "Search service unavailable"


class TriageNotFoundError(DomainError):
    message = "Triage not found"


class TriageNotAwaitingReviewError(DomainError):
    message = "Triage is not waiting for review"


class RateLimitExceededError(DomainError):
    message = "Too many requests"

    def __init__(self, message: str | None = None, *, retry_after: int = 60) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class TokenQuotaExceededError(RateLimitExceededError):
    message = "Daily AI usage quota exceeded"


class InvalidSignatureError(DomainError):
    message = "Invalid webhook signature"


class WebhookNotConfiguredError(DomainError):
    message = "Webhooks are not configured"


class InvalidPayloadError(DomainError):
    message = "Invalid webhook payload"


class UnknownVetError(DomainError):
    message = "Unknown vet_id"


_STATUS_BY_ERROR = {
    VisitNotFoundError: 404,
    PetNotFoundError: 404,
    SubscriptionExpiredError: 403,
    UserAlreadyExistsError: 409,
    InvalidCredentialsError: 401,
    InactiveUserError: 403,
    InvalidCursorError: 400,
    IntakeExtractionError: 422,
    LLMUnavailableError: 503,
    JobNotFoundError: 404,
    QueueUnavailableError: 503,
    SearchUnavailableError: 503,
    TriageNotFoundError: 404,
    InvalidSignatureError: 401,
    RateLimitExceededError: 429,
    TokenQuotaExceededError: 429,
    WebhookNotConfiguredError: 503,
    UnknownVetError: 422,
    InvalidPayloadError: 422,
    TriageNotAwaitingReviewError: 409,
}


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def handle_domain_error(request: Request, exc: DomainError) -> JSONResponse:
        status_code = _STATUS_BY_ERROR.get(type(exc), 400)
        headers = (
            {"WWW-Authenticate": "Bearer"}
            if status_code == 401 and not isinstance(exc, InvalidSignatureError)
            else None
        )
        if isinstance(exc, RateLimitExceededError):
            headers = {"Retry-After": str(exc.retry_after)}
        return JSONResponse(status_code=status_code, content={"detail": str(exc)}, headers=headers)
