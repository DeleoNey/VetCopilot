# Фаза 0: гігієна проєкту (.env.example, CI)
from pathlib import Path

import yaml

from app.core.config import Settings

ROOT = Path(__file__).resolve().parents[2]


def env_example() -> dict[str, str]:
    values = {}
    for line in (ROOT / ".env.example").read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


def test_env_example_documents_every_setting():
    missing = {name.upper() for name in Settings.model_fields} - set(env_example())
    assert not missing, f"додай у .env.example: {sorted(missing)}"


def test_env_example_contains_placeholders_instead_of_real_secrets():
    for key, value in env_example().items():
        if "KEY" in key or "SECRET" in key or "PASSWORD" in key:
            assert value.startswith("change-me"), f"{key} має бути заглушкою, а не справжнім секретом"


def load_ci() -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())


def test_ci_runs_lint_tests_and_docker_build():
    steps = [step.get("run", "") for job in load_ci()["jobs"].values() for step in job["steps"]]
    commands = "\n".join(steps)
    assert "uv sync --frozen" in commands
    assert "ruff check" in commands
    assert "pytest" in commands
    assert "docker build" in commands


def test_ci_runs_on_pull_requests_and_pushes():
    ci = load_ci()
    triggers = ci.get("on") or ci.get(True)  # YAML 1.1 читає ключ `on` як True
    assert "pull_request" in triggers
    assert "push" in triggers


def test_ci_has_read_only_permissions():
    assert load_ci().get("permissions") == {"contents": "read"}
