import asyncio
import os
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import create_async_engine

from alembic import command

ROOT = Path(__file__).resolve().parents[2]
URL = os.environ.get("TEST_POSTGRES_URL")

pytestmark = pytest.mark.skipif(not URL, reason="TEST_POSTGRES_URL is not set")

TABLES = {"ai_jobs", "users", "owners", "pets", "symptoms", "visits", "visit_symptoms"}


@pytest.fixture
def pg(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.chdir(ROOT)
    cfg = Config(str(ROOT / "alembic.ini"))
    command.downgrade(cfg, "base")
    yield cfg
    command.downgrade(cfg, "base")


def test_upgrade_creates_all_tables_on_postgres(pg):
    cfg = pg
    command.upgrade(cfg, "head")

    async def tables() -> set[str]:
        engine = create_async_engine(URL)
        try:
            async with engine.connect() as conn:
                return await conn.run_sync(lambda c: set(inspect(c).get_table_names()))
        finally:
            await engine.dispose()

    assert TABLES <= asyncio.run(tables())


def test_models_match_migrations_on_postgres(pg):
    cfg = pg
    command.upgrade(cfg, "head")
    command.check(cfg)


def test_downgrade_then_upgrade_roundtrip(pg):
    cfg = pg
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
