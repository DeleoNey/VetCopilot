# ДЗ 3: Alembic-міграції (синхронні тести: env.py сам запускає event loop)
import sqlite3
from pathlib import Path

import pytest
from alembic.config import Config

from alembic import command

ROOT = Path(__file__).resolve().parents[2]
TABLES = {"ai_jobs", "users", "owners", "pets", "symptoms", "visits", "visit_symptoms"}


@pytest.fixture
def migration_env(tmp_path, monkeypatch):
    """Окрема тимчасова SQLite-БД: env.py бере URL зі змінної DATABASE_URL."""
    db_file = tmp_path / "migrations.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_file}")
    monkeypatch.chdir(ROOT)
    return Config(str(ROOT / "alembic.ini")), db_file


def table_names(db_file: Path) -> set[str]:
    with sqlite3.connect(db_file) as conn:
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {name for (name,) in rows} - {"alembic_version"}


def test_upgrade_head_creates_all_tables(migration_env):
    cfg, db_file = migration_env
    command.upgrade(cfg, "head")
    assert table_names(db_file) == TABLES


def test_migrations_match_models(migration_env):
    """Якщо змінив модель, а нову міграцію не створив — тест впаде (CommandError)."""
    cfg, _ = migration_env
    command.upgrade(cfg, "head")
    command.check(cfg)


def test_downgrade_base_drops_all_tables(migration_env):
    cfg, db_file = migration_env
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    assert table_names(db_file) == set()


def test_users_table_has_hashed_password_column(migration_env):
    """ДЗ 5: друга міграція додає колонку hashed_password."""
    cfg, db_file = migration_env
    command.upgrade(cfg, "head")
    with sqlite3.connect(db_file) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(users)")}
    assert "hashed_password" in columns


def test_running_migrations_does_not_disable_application_loggers(migration_env):
    """env.py викликає logging.config.fileConfig: без disable_existing_loggers=False він глушить логери застосунку."""
    import logging

    logger = logging.getLogger("app.access")
    cfg, _ = migration_env

    command.upgrade(cfg, "head")

    assert logger.disabled is False
