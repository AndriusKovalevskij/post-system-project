from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, EmailStr, Field


class Role(str, Enum):
    client = "client"
    courier = "courier"
    operator = "operator"
    sorter = "sorter"
    admin = "admin"


class UserCreate(BaseModel):
    first_name: str = Field(min_length=1, max_length=50)
    last_name: str = Field(min_length=1, max_length=50)
    birth_year: int = Field(ge=1900, le=datetime.now().year)
    email: EmailStr
    phone: str = Field(pattern=r"^\+?[0-9 ]{6,20}$")
    password: str = Field(min_length=8, max_length=64)


class StaffCreate(UserCreate):
    role: Literal["courier", "operator", "sorter"]
    facility_id: str | None = None  # sorter: required (sorting centre). courier: optional home base


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UserOut(BaseModel):
    id: str
    first_name: str
    last_name: str
    birth_year: int
    email: str
    phone: str
    role: Role
    created_at: datetime
    facility_id: str | None = None


def to_out(doc: dict) -> UserOut:
    return UserOut(
        id=str(doc["_id"]),
        first_name=doc["first_name"],
        last_name=doc["last_name"],
        birth_year=doc["birth_year"],
        email=doc["email"],
        phone=doc["phone"],
        role=doc["role"],
        created_at=doc["created_at"],
        facility_id=doc.get("facility_id"),
    )