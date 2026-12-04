from fastapi import APIRouter

from app.api.v1 import ai, users, visits

api_router = APIRouter()
api_router.include_router(users.router)
api_router.include_router(visits.router)
api_router.include_router(ai.router)
