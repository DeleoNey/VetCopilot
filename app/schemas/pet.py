# PetCreate / PetOut
from datetime import datetime

from pydantic import BaseModel, Field


class PerCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    species: str = Field(min_length=1, max_length=50)
    owner_id: int = Field(gt=0)


class PetOut(BaseModel):
    id: int
    name: str
    species: str
    owner_id: int
    created_at: datetime
