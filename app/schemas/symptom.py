from pydantic import BaseModel


class SymptomOut(BaseModel):
    id: int
    name: str | None = None
