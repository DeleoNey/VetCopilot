# OwnerCreate / OwnerOut
import re
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class OwnerCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=255)
    phone: str = Field(pattern=r"^\+?[0-9]{9,15}$")

    @field_validator("phone", mode="before")
    @classmethod
    def clean_phone(cls, v):
        if isinstance(v, str):
            return re.sub(r"[\s\-()]", "", v)
        return v


class OwnerOut(BaseModel):
    id: int
    name: str
    phone: str = Field(pattern=rf"^\+?[0-9]{9, 15}$")
    subscription_active: bool
    created_at: datetime
