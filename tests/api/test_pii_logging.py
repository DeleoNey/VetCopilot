import json
import logging

from app.ai.intake import IntakeService
from app.ai.llm.fake import FakeLLM
from app.api.dependencies import get_intake_service
from app.core.logging_setup import JsonFormatter
from app.main import app


async def test_phone_and_email_from_a_request_never_reach_the_logs(client, caplog):
    llm = FakeLLM(['{"symptoms": ["cough"]}'])
    service = IntakeService(llm, cache_size=0)
    app.dependency_overrides[get_intake_service] = lambda: service
    text = "Rex coughs, call me +380671234567 or ivan.petrenko@example.com"

    with caplog.at_level(logging.DEBUG):
        response = await client.post("/api/v1/ai/intake", json={"text": text})

    assert response.status_code == 200
    rendered = "\n".join(JsonFormatter().format(record) for record in caplog.records)
    assert "380671234567" not in rendered
    assert "ivan.petrenko" not in rendered
    sent = "\n".join(m.content for m in llm.calls[0].messages)
    assert "380671234567" not in sent
    assert "ivan.petrenko" not in sent
    assert json.loads(response.text)["draft"]["symptoms"] == ["cough"]
