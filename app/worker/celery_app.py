from celery import Celery
from kombu import Exchange, Queue

from app.core.config import settings

DEAD_EXCHANGE = Exchange("ai.dead", type="direct")
AI_QUEUE = Queue(
    "ai",
    Exchange("ai", type="direct"),
    routing_key="ai",
    queue_arguments={
        "x-dead-letter-exchange": DEAD_EXCHANGE.name,
        "x-dead-letter-routing-key": "ai.dead",
    },
)
DEAD_QUEUE = Queue("ai.dead", DEAD_EXCHANGE, routing_key="ai.dead")

celery_app = Celery("vetcopilot", broker=settings.celery_broker_url, include=["app.worker.tasks"])
celery_app.conf.update(
    task_queues=(AI_QUEUE, DEAD_QUEUE),
    task_default_queue="ai",
    task_default_exchange="ai",
    task_default_routing_key="ai",
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_time_limit=settings.celery_task_time_limit,
    task_soft_time_limit=settings.celery_task_time_limit - 20,
    task_serializer="json",
    accept_content=["json"],
    broker_connection_retry_on_startup=True,
    timezone="UTC",
)
