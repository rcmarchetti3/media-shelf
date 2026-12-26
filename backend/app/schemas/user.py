import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class UserListItem(BaseModel):
    id: uuid.UUID
    username: str
    display_name: str
    role: str

    model_config = {"from_attributes": True}


class UserUpdate(BaseModel):
    display_name: str | None = Field(None, max_length=100)
    email: str | None = Field(None, max_length=255)


class PasswordChange(BaseModel):
    current_password: str = Field(max_length=128)
    new_password: str = Field(min_length=6, max_length=128)

    @field_validator("new_password")
    @classmethod
    def fits_bcrypt(cls, value: str) -> str:
        # bcrypt reads 72 bytes at most; newer versions refuse anything longer
        if len(value.encode()) > 72:
            raise ValueError("New password is too long")
        return value


class AdminUserUpdate(BaseModel):
    role: str | None = Field(None, pattern="^(admin|member)$")
    is_active: bool | None = None
