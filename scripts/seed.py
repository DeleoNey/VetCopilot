"""Тестові дані для ручної перевірки API в Swagger.

Запуск (спочатку `uv run alembic upgrade head`):
    uv run python -m scripts.seed
"""

import asyncio

from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models import Owner, Pet, User


async def main() -> None:
    async with SessionLocal() as session:
        if await session.get(User, 1) is not None:
            print("Вже заповнено (користувач id=1 існує).")
            return

        vet = User(
            name="Dr. Test", email="vet@example.com", hashed_password=hash_password("secret123")
        )
        active = Owner(name="Ivan", phone="+380671111111", subscription_active=True)
        expired = Owner(name="Petro", phone="+380672222222", subscription_active=False)
        session.add_all([vet, active, expired])
        await session.flush()

        session.add_all(
            [
                Pet(name="Rex", species="dog", owner_id=active.id),
                Pet(name="Tom", species="cat", owner_id=expired.id),
            ]
        )
        await session.commit()
        print("Готово: vet id=1, pet id=1 (активна підписка), pet id=2 (прострочена підписка).")


if __name__ == "__main__":
    asyncio.run(main())
