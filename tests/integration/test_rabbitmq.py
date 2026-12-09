import uuid

import pytest
from kombu import Connection
from kombu.exceptions import OperationalError

from app.worker.celery_app import celery_app
from app.worker.queue import CeleryJobQueue


@pytest.fixture(scope="module")
def broker_url() -> str:
    url = celery_app.conf.broker_url
    try:
        with Connection(url, connect_timeout=1) as conn:
            conn.ensure_connection(max_retries=0)
    except OperationalError, OSError:
        pytest.skip("RabbitMQ is not reachable")
    return url


def drain(url: str) -> list:
    messages = []
    with Connection(url) as conn:
        queue = conn.SimpleQueue(celery_app.amqp.queues["ai"])
        try:
            while True:
                message = queue.get(block=True, timeout=2)
                messages.append((message.headers, message.payload))
                message.ack()
        except queue.Empty:
            pass
        finally:
            queue.close()
    return messages


async def test_enqueue_puts_a_task_message_into_the_ai_queue(broker_url):
    drain(broker_url)
    job_id = uuid.uuid4()

    await CeleryJobQueue().enqueue_intake(job_id)

    [(headers, payload)] = drain(broker_url)
    assert headers["task"] == "ai.run_intake_job"
    assert payload[0] == [str(job_id)]


def test_ai_queue_is_declared_with_dead_letter_exchange(broker_url):
    with Connection(broker_url) as conn:
        queue = celery_app.amqp.queues["ai"](conn.default_channel)
        queue.declare()
        assert queue.queue_arguments["x-dead-letter-exchange"] == "ai.dead"
