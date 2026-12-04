# Спільні фікстури для всіх тестів (клієнт для API-тестів — у tests/api/conftest.py).
import os

# Settings() читається при імпорті app.*, тому змінні середовища ставимо ДО будь-якого імпорту застосунку.
# Так тести працюють без .env (наприклад, у CI) і ніколи не торкаються твоєї dev-бази vet.db.
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("SECRET_KEY", "test-only-secret-key-0123456789abcdef")
