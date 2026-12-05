import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator


Account = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=3,
        max_length=64,
    ),
]


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    account: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)
    appName: str | None = Field(default=None, max_length=32)

    @field_validator("account")
    @classmethod
    def normalize_account(cls, value: str) -> str:
        return value.strip().lower()


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    account: Account
    password: str = Field(min_length=8, max_length=128)
    display_name: str | None = Field(default=None, alias="displayName", max_length=64)

    @field_validator("account")
    @classmethod
    def validate_account_characters(cls, value: str) -> str:
        normalized = value.lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", normalized):
            raise ValueError("账号只能包含字母、数字、点、横线和下划线")
        return normalized

    @field_validator("display_name")
    @classmethod
    def normalize_display_name(cls, value: str | None) -> str | None:
        normalized = value.strip() if value else None
        return normalized or None
