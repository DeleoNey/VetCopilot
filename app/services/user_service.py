import asyncio

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import InactiveUserError, InvalidCredentialsError, UserAlreadyExistsError
from app.core.security import create_access_token, hash_password, verify_password
from app.models.user import User
from app.repositories.user_repo import UserRepository
from app.schemas.user import UserCreate


class UserService:
    def __init__(self, session: AsyncSession, users: UserRepository) -> None:
        self.session = session
        self.users = users

    async def register(self, data: UserCreate) -> User:
        email = data.email.lower()
        if await self.users.get_by_email(email) is not None:
            raise UserAlreadyExistsError()
        hashed = await asyncio.to_thread(hash_password, data.password)
        try:
            user = await self.users.add(name=data.name, email=email, hashed_password=hashed)
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise UserAlreadyExistsError() from None
        return user

    async def login(self, email: str, password: str) -> str:
        user = await self.users.get_by_email(email.lower())
        if user is None or user.hashed_password is None:
            raise InvalidCredentialsError("Incorrect email or password")
        if not await asyncio.to_thread(verify_password, password, user.hashed_password):
            raise InvalidCredentialsError("Incorrect email or password")
        if not user.is_active:
            raise InactiveUserError()
        return create_access_token(user.id)
