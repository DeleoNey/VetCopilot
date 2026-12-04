from app.worker.celery_app import celery_app
from app.worker.tasks import run_intake_job


def test_reliability_settings_are_enabled():
    conf = celery_app.conf
    assert conf.task_acks_late is True
    assert conf.task_reject_on_worker_lost is True
    assert conf.worker_prefetch_multiplier == 1
    assert conf.task_time_limit > conf.task_soft_time_limit > 0


def test_queue_has_dead_letter_exchange():
    queue = celery_app.amqp.queues["ai"]
    assert queue.queue_arguments["x-dead-letter-exchange"] == "ai.dead"


def test_task_is_registered_under_stable_name():
    assert run_intake_job.name == "ai.run_intake_job"
    assert run_intake_job.name in celery_app.tasks
