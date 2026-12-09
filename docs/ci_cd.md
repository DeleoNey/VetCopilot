# CI/CD

## Workflows (`.github/workflows/`)

| File | Trigger | What it does |
|------|---------|--------------|
| `ci.yml` | push / PR to `dev`, `main` | ruff; tests against real Postgres, RabbitMQ, Redis, DynamoDB Local and a single-node Mongo replica set; coverage gate (`--cov-fail-under=90`); fails if any integration test was skipped; `docker build` |
| `evals.yml` | PR label `run-evals`, Monday 05:00, manual | `replay`: `python -m evals.ci` over recorded cassettes, fails on threshold violations. `live-small`: only on schedule/manual, installs Ollama and runs a small live subset |
| `deploy.yml` | push to `main` | smoke test with docker compose (including 401 checks), then publish the image to GHCR. `deploy-aws` is disabled (`if: false`) |
| `security.yml` | push / PR / schedule | CodeQL, gitleaks, pip-audit |

All workflows use top-level `permissions: {contents: read}`; jobs that need more raise it per job.
Actions are pinned to version tags. `tests/unit/test_ci_workflows.py` enforces this.

## Eval replay

Replay uses recorded LLM responses from `evals/cassettes/*.jsonl`, so CI needs no model.
Thresholds live in `evals/thresholds_ci.json`.

Re-record after changing a prompt, schema, model or dataset (requires Ollama running locally):

```
uv run python -m evals.ci --record
```

A changed request yields `CassetteMiss` in replay, which says to re-record.
Commit the updated cassettes.

## Local setup

```
uv run pre-commit install
```

Hooks: ruff, YAML/merge-conflict/private-key/large-file checks, gitleaks, security tests.

## Branch protection (run once by the repo owner)

Not applied automatically. Example for `main`:

```
gh api -X PUT repos/DeleoNey/VetCopilot/branches/main/protection \
  -H "Accept: application/vnd.github+json" \
  --input - <<'JSON'
{
  "required_status_checks": {"strict": true, "contexts": ["lint", "test", "docker"]},
  "enforce_admins": false,
  "required_pull_request_reviews": {"required_approving_review_count": 0},
  "restrictions": null
}
JSON
```

Check the job names against the first real run before enabling.

## Real AWS deploy

The `deploy-aws` job is switched off. To enable it: create an IAM role trusting GitHub OIDC for
this repo, set the role ARN as a repository variable, create a `production` environment with
required reviewers, then remove `if: false`. No long-lived AWS keys are used.

## Local stack

```
cp .env.example .env
docker compose up -d db mongo rabbitmq redis dynamodb
uv run alembic upgrade head
uv run python -m app.webhooks.cli
uv run fastapi dev app/main.py
uv run celery -A app.worker.celery_app worker -Q ai -c 1
```

Postgres holds the data and LangGraph checkpoints, Redis holds rate limits and token quotas,
Mongo holds RAG chunks, DynamoDB Local holds webhook idempotency and delivery logs,
RabbitMQ carries Celery jobs. Test doubles live in `tests/fakes.py` and `evals/fakes.py`.
