import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"


def load(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text())


def triggers(workflow: dict) -> dict:
    return workflow.get("on") or workflow.get(True)


def all_steps(workflow: dict) -> list[dict]:
    return [step for job in workflow["jobs"].values() for step in job["steps"]]


def test_every_workflow_is_valid_yaml_with_least_privilege_defaults():
    for path in WORKFLOWS.glob("*.yml"):
        workflow = yaml.safe_load(path.read_text())
        assert workflow["permissions"] == {"contents": "read"}, path.name
        assert workflow["jobs"], path.name


def test_actions_are_pinned_to_a_version_not_a_branch():
    for path in WORKFLOWS.glob("*.yml"):
        for step in all_steps(yaml.safe_load(path.read_text())):
            uses = step.get("uses")
            if uses:
                ref = uses.split("@", 1)[1]
                assert re.fullmatch(r"v\d+(\.\d+)*|[0-9a-f]{40}", ref), f"{path.name}: {uses}"


def test_ci_starts_all_services_and_runs_integration_tests_with_coverage_gate():
    ci = load("ci.yml")
    services = ci["jobs"]["test"]["services"]
    assert {"postgres", "rabbitmq", "redis", "dynamodb"} <= set(services)
    commands = "\n".join(step.get("run", "") for step in all_steps(ci))
    assert "mongo:7" in commands and "--replSet" in commands
    assert "--cov-fail-under=" in commands
    env = ci["jobs"]["test"]["env"]
    assert {"TEST_POSTGRES_URL", "TEST_REDIS_URL", "CELERY_BROKER_URL"} <= set(env)


def test_ci_uses_uv_cache_and_cancels_superseded_runs():
    ci = load("ci.yml")
    setups = [s for s in all_steps(ci) if s.get("uses", "").startswith("astral-sh/setup-uv")]
    assert setups and all(s["with"]["enable-cache"] for s in setups)
    assert ci["concurrency"]["cancel-in-progress"] is True


def test_evals_workflow_runs_on_label_or_schedule_and_fails_on_thresholds():
    evals = load("evals.yml")
    assert "schedule" in triggers(evals)
    replay = evals["jobs"]["replay"]
    assert "run-evals" in replay["if"]
    commands = "\n".join(step.get("run", "") for step in replay["steps"])
    assert "python -m evals.ci" in commands
    assert "--record" not in commands


def test_live_evals_never_run_on_pull_requests():
    live = load("evals.yml")["jobs"]["live-small"]
    assert "pull_request" not in live["if"]


def test_deploy_runs_only_on_main_and_publishes_after_the_smoke_test():
    deploy = load("deploy.yml")
    assert triggers(deploy)["push"]["branches"] == ["main"]
    assert deploy["jobs"]["publish"]["needs"] == "smoke"
    assert deploy["jobs"]["publish"]["permissions"]["packages"] == "write"


def test_real_aws_deploy_stays_disabled_and_uses_oidc_with_manual_approval():
    job = load("deploy.yml")["jobs"]["deploy-aws"]
    assert job["if"] is False
    assert job["environment"] == "production"
    assert job["permissions"]["id-token"] == "write"
    text = (WORKFLOWS / "deploy.yml").read_text()
    assert "role-to-arn" in text
    assert "AWS_SECRET_ACCESS_KEY" not in text
    assert "aws-access-key-id" not in text.lower()


def test_dependabot_watches_python_actions_and_docker():
    config = yaml.safe_load((ROOT / ".github" / "dependabot.yml").read_text())
    assert {u["package-ecosystem"] for u in config["updates"]} == {"uv", "github-actions", "docker"}


def test_pre_commit_runs_ruff_secret_scan_and_security_tests():
    config = yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text())
    hooks = {hook["id"] for repo in config["repos"] for hook in repo["hooks"]}
    assert {"ruff-check", "gitleaks", "detect-private-key", "security-tests"} <= hooks


def test_smoke_test_checks_authentication_is_enforced():
    text = (WORKFLOWS / "deploy.yml").read_text()
    assert text.count('= "401"') >= 2
