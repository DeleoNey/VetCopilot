from dataclasses import dataclass


@dataclass(frozen=True)
class DeliveryAttempt:
    triage_id: str
    attempt: int
    status: str
    http_status: int | None
    error: str | None
    attempted_at: str
