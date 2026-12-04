# План: Vet Clinic API (FastAPI + Pydantic + SQLAlchemy, async)

## 0. Середовище

```bash
cd /Users/maksleskiv/Documents/fatslearn
source .venv/bin/activate              # активувати env (виходить: deactivate)

uv run fastapi dev app/main.py         # dev-сервер, http://127.0.0.1:8000/docs
uv run pytest                          # тести
uv run ruff check .                    # лінтер
uv add <пакет>                         # додати залежність (оновлює pyproject + uv.lock)
```

Щоб VS Code не підсвічував «бібліотеку не встановлено»: `Cmd+Shift+P` → **Python: Select Interpreter** →
`./.venv/bin/python` (я вже прописав це в `.vscode/settings.json`, може знадобитись **Reload Window**).

Версії: Python 3.14.6, FastAPI 0.165, Pydantic 2.14, SQLAlchemy 2.1, Alembic 1.20, pytest 9.

---



## 1. Структура та відповідальність шарів

```
app/
├── main.py            створити FastAPI, lifespan, include_router, реєстрація exception handlers
├── core/
│   ├── config.py      Settings (pydantic-settings, .env)
│   └── exceptions.py  доменні винятки + register_exception_handlers(app)
├── db/
│   ├── base.py        Base (DeclarativeBase)
│   └── session.py     engine + async_sessionmaker
├── models/            SQLAlchemy: ТАБЛИЦІ (user, owner, pet, symptom, visit)
├── schemas/           Pydantic: ФОРМА ДАНИХ на вході/виході API
├── repositories/      SQL-запити (select/add/delete). Без commit, без бізнес-правил
├── services/          бізнес-правила + межі транзакції (commit)
└── api/
    ├── dependencies.py  get_db, Pagination, get_*_service, Annotated-аліаси
    └── v1/              тонкі роутери
tests/
```

**Хто кого може імпортувати (стрілка = «знає про»):**

```
api  →  services  →  repositories  →  models  →  db.base
 │          │
 └────→ schemas (Pydantic)         core (config, exceptions) — доступний усім
```


| Шар                     | Що пише                                                                                       | Чого НЕ робить                                          |
| ----------------------- | --------------------------------------------------------------------------------------------- | ------------------------------------------------------- |
| **router** (`api/v1/`*) | приймає запит, викликає service, задає `response_model`/`status_code`                         | SQL, `if` з бізнес-правилами, `commit`                  |
| **service**             | перевіряє бізнес-правила, оркеструє кілька repo, **робить** `commit()`, кидає доменні винятки | HTTP (`HTTPException`, статус-коди), SQL-запити напряму |
| **repository**          | `select/insert/update/delete`, `selectinload`, `flush()`                                      | `commit()`, бізнес-правила, HTTP                        |
| **model**               | колонки, FK, `relationship`                                                                   | методи з логікою, Pydantic                              |
| **schema**              | типи, `Field`-обмеження, формальні валідатори                                                 | звернення до БД                                         |


Конвертація між світами (запам'ятай): `VisitCreate` (Pydantic) → service розпаковує в поля →
repo створює `Visit` (ORM) → service повертає **ORM-об'єкт** → `response_model=VisitOut` сам робить
`VisitOut.model_validate(orm_obj)` (завдяки `from_attributes=True`). Service **не** повертає `*Out`-схему.

---



## 2. Бізнес-вимоги

**Домен:** ветеринарна клініка. Ветеринар (`User`) реєструє **візит** (`Visit`) тварини (`Pet`) з переліком
**симптомів** (`Symptom`). Тварина належить власнику (`Owner`), який має підписку на послуги клініки.

Кожне правило має номер (BR-N) — по ньому пиши тести й коментарі в коді.

### 2.1 Правила для візитів


| №     | Правило                                                                                                                                                                     | Де перевіряємо              | Результат                            |
| ----- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------- | ------------------------------------ |
| BR-1  | Візит створюється лише для **існуючої** тварини                                                                                                                             | service                     | `PetNotFoundError` → **404**         |
| BR-2  | Власник тварини має `subscription_active = True`                                                                                                                            | service                     | `SubscriptionExpiredError` → **403** |
| BR-3  | `visit_date` **не в майбутньому**                                                                                                                                           | schema (`field_validator`)  | **422**                              |
| BR-4  | Мінімум **1 симптом**; назви очищаються від пробілів, приводяться до нижнього регістру, дублі прибираються, порожні рядки відкидаються                                      | schema                      | **422**                              |
| BR-5  | Симптоми живуть у довіднику `symptoms`: для кожної назви — знайти або створити (без дублікатів у БД)                                                                        | service + repo              | —                                    |
| BR-6  | Ветеринар візиту = **поточний автентифікований користувач**; клієнт `vet_id` не передає                                                                                     | dependency                  | до ДЗ 5 — заглушка (див. 2.4)        |
| BR-7  | `pet_id` візиту **не змінюється** після створення (у `VisitUpdate` цього поля немає)                                                                                        | schema                      | зайве поле → **422**                 |
| BR-8  | PATCH змінює **лише передані поля** (`exclude_unset`). Явний `"notes": null` — очищає нотатки. `null` для `visit_date`/`symptoms` заборонений; порожнє тіло `{}` заборонене | schema                      | **422**                              |
| BR-9  | Оновлені `visit_date` і `symptoms` проходять ті самі перевірки, що й при створенні (BR-3, BR-4); список симптомів **замінюється повністю**                                  | schema + service            | —                                    |
| BR-10 | DELETE — жорстке видалення візиту. Рядки `visit_symptoms` зникають разом із ним, довідник `symptoms` **не** чіпаємо                                                         | model (`ondelete=CASCADE`)  | **204**                              |
| BR-11 | Список візитів: `limit` 1–100 (за замовч. 10), `offset` ≥ 0; сортування `visit_date DESC, id DESC`; опційний фільтр `pet_id`; у відповіді `total`                           | dependency + repo           | —                                    |
| BR-12 | Візити тварини за останні **90 днів** з симптомами — **максимум 2 SQL-запити**                                                                                              | repo                        | перевіряє тест на N+1                |
| BR-13 | Створення візиту — **одна транзакція**: якщо щось падає, не зберігається нічого (ні візит, ні нові симптоми)                                                                | service (`commit` один раз) | rollback                             |




### 2.2 Правила для власників і тварин (мінімум, щоб було що перевіряти)


| №     | Правило                                                                                     | Де                                            | Результат                           |
| ----- | ------------------------------------------------------------------------------------------- | --------------------------------------------- | ----------------------------------- |
| BR-20 | Телефон власника унікальний                                                                 | БД `unique` + service ловить `IntegrityError` | `OwnerAlreadyExistsError` → **409** |
| BR-21 | Тварина обов'язково має власника (`owner_id` існує)                                         | service                                       | `OwnerNotFoundError` → **404**      |
| BR-22 | Підписку власника в тестах вмикай/вимикай напряму в БД (ендпоінт для цього не обов'язковий) | —                                             | —                                   |


Ендпоінти `POST /owners` і `POST /pets` — **необов'язкові**: у тестах власника й тварину можна створювати через repo/сесію.

### 2.3 Автентифікація (ДЗ 5)


| №     | Правило                                                                                 | Результат                                           |
| ----- | --------------------------------------------------------------------------------------- | --------------------------------------------------- |
| BR-30 | Email користувача унікальний                                                            | **409**                                             |
| BR-31 | Пароль мінімум 8 символів, у БД лише argon2-хеш; у відповідях хеш **ніколи**            | —                                                   |
| BR-32 | Створювати візит може лише автентифікований **активний** ветеринар (`is_active = True`) | немає/поганий токен → **401**; неактивний → **403** |
| BR-33 | Токен живе 30 хв (JWT, `sub` = user id)                                                 | прострочений → **401**                              |




### 2.4 Наскрізні вимоги

- **Час:** у БД і в API — лише UTC з часовим поясом. API приймає ISO 8601 **з зсувом** (`2026-11-20T10:30:00Z`); дата без пояса → 422.
- **Формат помилок:** завжди `{"detail": "..."}` для наших доменних помилок; 422 від Pydantic лишається стандартним.
- **Таблиця помилок:**


| Ситуація                    | Виняток (у `core/exceptions.py`)                     | HTTP |
| --------------------------- | ---------------------------------------------------- | ---- |
| візиту немає                | `VisitNotFoundError`                                 | 404  |
| тварини немає               | `PetNotFoundError`                                   | 404  |
| власника немає              | `OwnerNotFoundError`                                 | 404  |
| підписка прострочена        | `SubscriptionExpiredError`                           | 403  |
| телефон/email уже існує     | `OwnerAlreadyExistsError` / `UserAlreadyExistsError` | 409  |
| невірний логін/пароль/токен | `InvalidCredentialsError`                            | 401  |


- **Ветеринар до ДЗ 5:** зроби залежність `get_current_vet`, яка поки повертає заглушку (`User` з `id=1`, `name="Dr. Test"`;
для ДЗ 3–4 цей запис створюється в тесті/seed). У ДЗ 5 заміниш тіло залежності на реальну перевірку токена —
роутери й сервіси не зміняться. У ДЗ 2 (in-memory) просто став `vet_name = "Dr. Test"`.
- **Порядок перевірок у** `create_visit`**:** тварина існує (BR-1) → підписка (BR-2) → симптоми (BR-5) → візит → `commit` (BR-13).

---



## 3. SQLAlchemy-моделі (`app/models/`)

Стиль: `Mapped[...]` + `mapped_column(...)`. Час: `DateTime(timezone=True)` і `server_default=func.now()`.
Позначки: **PK** — первинний ключ, **FK** — зовнішній ключ, **UQ** — унікальне, **IDX** — індекс.

### `User` — таблиця `users` (ветеринар) — вже є


| Поле            | Тип          | Обмеження                                                                 |
| --------------- | ------------ | ------------------------------------------------------------------------- |
| id              | int          | PK                                                                        |
| name            | str(255)     | not null                                                                  |
| email           | str(255)     | not null, UQ                                                              |
| is_active       | bool         | not null, default `True`                                                  |
| created_at      | datetime(tz) | not null, `server_default=now()`                                          |
| hashed_password | str(255)     | **додається в ДЗ 5 окремою Alembic-міграцією** (вправа на другу міграцію) |




### `Owner` — `owners`


| Поле                | Тип          | Обмеження                        |
| ------------------- | ------------ | -------------------------------- |
| id                  | int          | PK                               |
| name                | str(255)     | not null                         |
| phone               | str(32)      | not null, UQ                     |
| subscription_active | bool         | not null, default `True`         |
| created_at          | datetime(tz) | not null, `server_default=now()` |


Зв'язок: `pets: Mapped[list[Pet]]` (`back_populates="owner"`).

### `Pet` — `pets`


| Поле       | Тип          | Обмеження                                               |
| ---------- | ------------ | ------------------------------------------------------- |
| id         | int          | PK                                                      |
| name       | str(100)     | not null                                                |
| species    | str(50)      | not null                                                |
| owner_id   | int          | not null, FK → `owners.id` (`ondelete="RESTRICT"`), IDX |
| created_at | datetime(tz) | not null, `server_default=now()`                        |


Зв'язки: `owner`, `visits`.

### `Symptom` — `symptoms` (довідник)


| Поле | Тип      | Обмеження                                       |
| ---- | -------- | ----------------------------------------------- |
| id   | int      | PK                                              |
| name | str(100) | not null, UQ (зберігається у нижньому регістрі) |


Зв'язок: `visits` (M2M через `visit_symptoms`).

### `Visit` — `visits`


| Поле       | Тип          | Обмеження                                   |
| ---------- | ------------ | ------------------------------------------- |
| id         | int          | PK                                          |
| pet_id     | int          | not null, FK → `pets.id` (`RESTRICT`)       |
| vet_id     | int          | not null, FK → `users.id` (`RESTRICT`), IDX |
| visit_date | datetime(tz) | not null                                    |
| notes      | Text         | nullable                                    |
| created_at | datetime(tz) | not null, `server_default=now()`            |


Складений індекс `(pet_id, visit_date)` — під запит «візити тварини за 90 днів» (BR-12).
Зв'язки: `pet`, `vet` (→ `User`), `symptoms` (M2M).

### `visit_symptoms` — таблиця-посередник (`Table(...)` у `models/visit.py`)


| Поле       | Тип | Обмеження                                     |
| ---------- | --- | --------------------------------------------- |
| visit_id   | int | PK, FK → `visits.id`, `ondelete="CASCADE"`    |
| symptom_id | int | PK, FK → `symptoms.id`, `ondelete="RESTRICT"` |




### Загальні правила для моделей

- `relationship(back_populates=...)` з **обох** боків.
- На зв'язках, які можуть бути не завантажені, став `lazy="raise"` — замість загадкового `MissingGreenlet`
отримаєш зрозумілу помилку «забув `selectinload`».
- Кожну модель **імпортуй у** `app/models/__init__.py`, інакше Alembic її не побачить.
- У моделях немає логіки — лише структура.

---



## 4. Pydantic-схеми (`app/schemas/`)

Одна сутність = кілька схем, бо форма даних у різних ситуаціях різна:


| Схема     | Коли       | Правило                                                      |
| --------- | ---------- | ------------------------------------------------------------ |
| `*Create` | тіло POST  | лише те, що задає клієнт; **без** id, created_at, vet_id     |
| `*Update` | тіло PATCH | усі поля опціональні                                         |
| `*Out`    | відповідь  | id + службові поля; `from_attributes=True`; **без** секретів |


Для вхідних схем став `model_config = ConfigDict(extra="forbid")` — клієнт, який надішле зайве поле
(наприклад `vet_id` чи `id`), одразу отримає 422 замість мовчазного ігнорування.

### `schemas/visit.py`

`VisitCreate` (ДЗ 1)


| Поле       | Тип             | Обмеження                                    | Правило                                       |
| ---------- | --------------- | -------------------------------------------- | --------------------------------------------- |
| pet_id     | int             | `gt=0`                                       | —                                             |
| symptoms   | list[str]       | `min_length=1`; кожен елемент 1–100 символів | BR-4: нормалізація (strip, lower, без дублів) |
| visit_date | `AwareDatetime` | обов'язкове                                  | BR-3: не в майбутньому                        |
| notes      | str | None      | `max_length=2000`, default `None`            | —                                             |


`AwareDatetime` відкидає дати без часового поясу; без цього порівняння з `datetime.now(UTC)` дало б `TypeError`.

`VisitUpdate` (PATCH)


| Поле       | Тип                           | Правило                                                     |
| ---------- | ----------------------------- | ----------------------------------------------------------- |
| visit_date | `AwareDatetime | None = None` | якщо передано — не в майбутньому; `null` заборонений        |
| symptoms   | `list[str] | None = None`     | якщо передано — мінімум 1, нормалізація; `null` заборонений |
| notes      | `str | None = None`           | `null` дозволений (очищає нотатки)                          |


`pet_id` тут **немає** (BR-7). Заборону `null` і порожнього тіла роби в `model_validator(mode="after")`,
дивлячись на `self.model_fields_set` (множина реально переданих полів — це та сама інформація, що лежить в основі `exclude_unset`).

`VisitOut` (відповідь)


| Поле       | Тип        | Звідки береться          |
| ---------- | ---------- | ------------------------ |
| id         | int        | `visit.id`               |
| pet_id     | int        | `visit.pet_id`           |
| vet_name   | str        | `visit.vet.name`         |
| visit_date | datetime   | `visit.visit_date`       |
| symptoms   | list[str]  | назви з `visit.symptoms` |
| notes      | str | None | `visit.notes`            |
| created_at | datetime   | `visit.created_at`       |


У ДЗ 1 це прості поля. З ДЗ 3 `vet_name` і `symptoms` треба «дістати» з ORM:
`vet_name: str = Field(validation_alias=AliasPath("vet", "name"))` та
`field_validator("symptoms", mode="before")`, що перетворює список `Symptom` на список назв.
Для цього `vet` і `symptoms` **мають бути завантажені** в repo (`joinedload`/`selectinload`).

### Решта схем


| Файл         | Схема               | Поля                                                                           |
| ------------ | ------------------- | ------------------------------------------------------------------------------ |
| `common.py`  | `Page[T]` (Generic) | `items: list[T]`, `total: int`, `limit: int`, `offset: int`                    |
| `common.py`  | `ErrorResponse`     | `detail: str` (для `responses={404: {"model": ErrorResponse}}` у документації) |
| `owner.py`   | `OwnerCreate`       | `name` (1–255), `phone` (шаблон `^\+?\d{9,15}$`)                               |
| `owner.py`   | `OwnerOut`          | `id`, `name`, `phone`, `subscription_active`, `created_at`                     |
| `pet.py`     | `PetCreate`         | `name` (1–100), `species` (1–50), `owner_id` (`gt=0`)                          |
| `pet.py`     | `PetOut`            | `id`, `name`, `species`, `owner_id`, `created_at`                              |
| `symptom.py` | `SymptomOut`        | `id`, `name` (за потреби)                                                      |
| `user.py`    | `UserCreate`        | `name`, `email: EmailStr`, `password` (8–128) — пароль додаєш у ДЗ 5           |
| `user.py`    | `UserResponse`      | `id`, `name`, `email`, `is_active` — **без** пароля/хеша                       |
| `user.py`    | `Token`             | `access_token: str`, `token_type: str = "bearer"`                              |




### Що перевіряє схема, а що service


| Перевірка                                                   | Схема | Service                    |
| ----------------------------------------------------------- | ----- | -------------------------- |
| формат, довжина, діапазон, «не в майбутньому», нормалізація | ✅     |                            |
| тварина/власник існують                                     |       | ✅                          |
| підписка активна                                            |       | ✅                          |
| унікальність (phone, email)                                 |       | ✅ (через `IntegrityError`) |
| транзакція, `commit`                                        |       | ✅                          |


---



## 5. Покроковий план



### ДЗ 1 — Pydantic (`schemas/visit.py`, `tests/unit/test_visit_schemas.py`)

1. Напиши `VisitCreate` (розділ 4: `pet_id`, `symptoms`, `visit_date`, `notes`; `extra="forbid"`).
2. Додай валідатори BR-3 (майбутня дата) і BR-4 (мінімум один симптом + нормалізація).
3. Напиши `VisitUpdate` (BR-7, BR-8) і `VisitOut` з `from_attributes=True` — поля з розділу 4.
4. Тести (`def test_...`, звичайні) — по вимогах: валідний випадок; BR-3 дата в майбутньому → `pytest.raises(ValidationError)`;
  BR-4 порожній/лише пробіли `symptoms` → `ValidationError`, дублі й регістр нормалізуються; naive datetime → `ValidationError`;
   зайве поле (`vet_id`) → `ValidationError`; BR-8 `VisitUpdate` з `visit_date=None` та `{}` → `ValidationError`.
5. Перевірка: `uv run pytest`.



### ДЗ 2 — FastAPI без БД

Мета: побачити DI та шари, поки БД немає. Все in-memory.

1. `repositories/memory.py`: клас `InMemoryVisitRepository` (`dict[int, dict]` + лічильник id) з методами
  `list(limit, offset, pet_id=None)` (повертає `(items, total)`, сортування за BR-11), `get(id)`, `create(data)`,
   `update(id, data)`, `delete(id)` — `async def`, хоч await всередині немає: інтерфейс має збігатися з майбутнім SQL-репозиторієм.
   `vet_name` ставиш заглушкою `"Dr. Test"` (розділ 2.4), `created_at = datetime.now(UTC)`.
2. `api/dependencies.py`: `class Pagination` (BR-11: `limit: int = Query(10, ge=1, le=100)`, `offset: int = Query(0, ge=0)`);
  `get_visit_repo` повертає **один спільний екземпляр** (модульна змінна: in-memory сховище не має жити на один запит).
3. `api/v1/visits.py`: 5 ендпоінтів. `POST` → `status_code=201`, `DELETE` → `204` (без тіла),
  відсутній id → `HTTPException(404, "Visit not found")`. `PATCH`: `data.model_dump(exclude_unset=True)` (BR-8).
   `GET /visits` повертає `Page[VisitOut]` і приймає опційний `pet_id`.
4. `api/v1/router.py` збирає роутери, `main.py` підключає з `prefix="/api/v1"`.
5. Тести (`tests/conftest.py` + `tests/api/test_visits.py`): фікстура `client` на
  `httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")`;
   сховище між тестами очищай (override залежності на свіжий репозиторій для кожного тесту).
   Мінімум: створити → 201; отримати → 200; неіснуючий id → 404. Додатково: PATCH `{}` → 422 (BR-8), DELETE → 204 (BR-10).
   `asyncio_mode = "auto"` уже ввімкнено, `@pytest.mark.asyncio` не потрібен.



### ДЗ 3 — SQLAlchemy + Alembic

1. Прочитай розділ 3: усі таблиці, ключі й індекси — з нього.
2. `core/config.py`: `Settings` (`database_url = "sqlite+aiosqlite:///./vet.db"`, читається з `.env`).
3. `db/session.py`: `create_async_engine(settings.database_url)`, `async_sessionmaker(engine, expire_on_commit=False)`.
4. Моделі `owner/pet/symptom/visit` (розділ 3) + імпорти в `models/__init__.py`.
5. `uv run alembic init -t async alembic` (саме `-t async`!). У `alembic/env.py`:
  `from app.models import *`-подібний імпорт, `target_metadata = Base.metadata`, URL із `settings`.
6. `uv run alembic revision --autogenerate -m "initial tables"` → **прочитай згенерований файл**
  → `uv run alembic upgrade head`.
7. `repositories/visit_repo.py`: `list_for_pet_since(pet_id, days=90)`:
  `select(Visit).where(pet_id, visit_date >= now-90d).options(selectinload(Visit.symptoms), joinedload(Visit.vet))` (BR-12).
   `echo=True` — переконайся, що запитів 1–2 (а не 1+N).
8. Тест на N+1: `event.listen(engine.sync_engine, "before_cursor_execute", counter)` → створи 5 візитів →
  виклич метод → `assert counter.count <= 2`.
   Нюанс: SQLite не зберігає часовий пояс (повертає naive datetime) — у PostgreSQL (ДЗ 5) цього не буде.



### ДЗ 4 — Router → Service → Repository

1. `core/exceptions.py`: винятки з таблиці розділу 2.4 (прості класи без знання про HTTP) +
  `register_exception_handlers(app)`, що мапить їх на 404/403/409/401 з тілом `{"detail": ...}`.
2. `api/dependencies.py` — ланцюжок: `get_db` (yield; rollback при винятку) → `get_visit_repo(db)` →
  `get_visit_service(db, repo...)`. Усі, хто просить `get_db`, отримують **одну сесію на запит**.
   Аліас: `DbSession = Annotated[AsyncSession, Depends(get_db)]`.
3. `VisitService.create_visit(data, vet)` (BR-1, BR-2, BR-5, BR-13). `vet` приходить із заглушки `get_current_vet`:
  `pet = pet_repo.get(...)` (нема → `PetNotFoundError`) → `pet.owner.subscription_active` (ні → `SubscriptionExpiredError`) →
   `symptom_repo.get_or_create` для кожної назви → `visit_repo.create(...)` → `await session.commit()` →
   перечитати візит із `selectinload` (бо `refresh()` не завантажує зв'язки) → повернути ORM.
4. `update_visit` (BR-8, BR-9): `data.model_dump(exclude_unset=True)`; `symptoms` обробляй окремо (замінити список повністю).
  Пам'ятай: клієнт може надіслати `"notes": null` — це явне «очистити», а не «не змінювати».
5. Роутер лишається тонким: `return await service.create_visit(...)`.
6. Тести: у `conftest.py` створи тестовий engine (`sqlite+aiosqlite:///:memory:`), `Base.metadata.create_all`,
  `app.dependency_overrides[get_db] = ...`. Мінімум 5, по вимогах: створення (BR-5 — симптом не дублюється при другому візиті),
   404 тварини (BR-1), 403 за протермінованої підписки (BR-2), PATCH частково (BR-8), DELETE (BR-10).
   Бонус: тест BR-13 — якщо падає створення візиту, нові симптоми не лишаються в БД.
   (Якщо в тестах «no such table» — кожне з'єднання до `:memory:` отримало свою БД: використай `StaticPool` або файл.)



### ДЗ 5 — просунуте

- `uv add pyjwt "pwdlib[argon2]"`. `core/security.py`: `hash_password`, `verify_password`, `create_access_token` (BR-31, BR-33).
Колонка `hashed_password` — нова Alembic-міграція. `POST /auth/register` (BR-30), `POST /auth/token`.
Замінюєш тіло `get_current_vet` через `OAuth2PasswordBearer` (BR-32); `POST /visits` вимагає `CurrentVet`.
(Не `python-jose` і не `passlib` — вони більше не підтримуються.)
- Cursor-пагінація: `where(Visit.id < cursor).order_by(Visit.id.desc()).limit(n)`; у відповіді `next_cursor`.
- `request_id`: middleware кладе uuid у `ContextVar`; логер читає його звідти — сигнатури всіх шарів міняти не треба.
- Docker: `Dockerfile` + `docker-compose.yml` (api + postgres), команда старту
`alembic upgrade head && fastapi run app/main.py`. Для Postgres: `postgresql+asyncpg://...` (asyncpg вже встановлений).

---



## 6. Чекліст «не роби так»

- `def` + синхронний драйвер/`requests` усередині `async def` — блокує event loop.
- `commit()` у repository; бізнес-перевірки у `field_validator`; `HTTPException` у service.
- Одна модель на все (Create = Out = ORM) — витік полів.
- Lazy-доступ до `relationship` у async — потрібен `selectinload`/`joinedload` у repo.
- Нова модель без імпорту в `app/models/__init__.py` — міграція її не побачить.
- Подія/лист **до** `commit()` — якщо коміт впаде, подія вже пішла.
- Observer/Strategy додавай **після** ДЗ 4, коли основний потік працює.

