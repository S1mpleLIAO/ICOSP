"""Validated requests for local accounts and personal profiles."""
import re
from typing import Annotated

from pydantic import AfterValidator, AliasChoices, BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator

from icosp.core.errors import ApiError


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    @field_validator("*")
    @classmethod
    def valid_text(cls, value):
        if isinstance(value, str) and (
            "\x00" in value or any(0xD800 <= ord(char) <= 0xDFFF for char in value)
        ):
            raise ValueError("文本含无效字符")
        return value


EMAIL_LOCAL = re.compile(r"[a-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[a-z0-9!#$%&'*+/=?^_`{|}~-]+)*")
EMAIL_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
USERNAME = re.compile(r"[A-Za-z0-9_]{3,32}", re.ASCII)
COMMON_PASSWORDS = {
    "passwordpassword", "passwordpasswordpassword", "123456789012345",
    "1234567890123456", "12345678901234567890", "qwertyuiopasdfghjkl",
    "qwertyuiopasdfgh", "iloveyouiloveyou", "letmeinletmeinletmein",
    "correcthorsebatterystaple",
}


def reject_common_password(value: str, info: ValidationInfo) -> str:
    if value.casefold() in COMMON_PASSWORDS or len(set(value)) == 1:
        raise ApiError(400, "INVALID_FIELD", "请避开常用密码", info.field_name)
    return value


NewPassword = Annotated[str, Field(min_length=15, max_length=128), AfterValidator(reject_common_password)]


class RegistrationRequest(Input):
    email: str = Field(max_length=512)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        value = value.strip().lower()
        local, _, domain = value.partition("@")
        labels = domain.split(".")
        if (len(value) > 254 or len(local) > 64 or not EMAIL_LOCAL.fullmatch(local)
                or len(labels) < 2 or not all(EMAIL_LABEL.fullmatch(label) for label in labels)):
            raise ApiError(400, "INVALID_FIELD", "邮箱格式无效", "email")
        return value


class Registration(Input):
    challenge_token: str = Field(min_length=1, max_length=512)
    username: str = Field(min_length=3, max_length=32)
    password: NewPassword
    display_name: str = Field(min_length=1, max_length=80)

    @field_validator("username")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        if not USERNAME.fullmatch(value):
            raise ApiError(400, "INVALID_FIELD", "用户名须为 3–32 位 ASCII 字母、数字或下划线", "username")
        return value.lower()

    @field_validator("display_name")
    @classmethod
    def nonblank_name(cls, value: str) -> str:
        if not value.strip():
            raise ApiError(400, "INVALID_FIELD", "昵称不能为空", "display_name")
        return value


class Login(Input):
    identifier: str = Field(min_length=1, max_length=512)
    password: str = Field(min_length=1, max_length=128)


class ProfilePatch(Input):
    profile_rev: int = Field(ge=1, le=9223372036854775807)
    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    full_name: str | None = Field(default=None, max_length=80)
    phone: str | None = Field(default=None, max_length=32)
    organization: str | None = Field(default=None, max_length=128)
    department: str | None = Field(default=None, max_length=128)
    avatar_ref: None = None

    @model_validator(mode="after")
    def validate_changes(self):
        if self.model_fields_set == {"profile_rev"}:
            raise ApiError(400, "INVALID_FIELD", "请至少提供一个可修改字段")
        if "display_name" in self.model_fields_set and not (self.display_name or "").strip():
            raise ApiError(400, "INVALID_FIELD", "昵称不能为空", "display_name")
        return self


class PasswordChange(Input):
    current_password: str = Field(min_length=1, max_length=128,
                                  validation_alias=AliasChoices("current_password", "old_password"))
    new_password: NewPassword


class PasswordReset(Input):
    challenge_token: str = Field(min_length=1, max_length=512)
    new_password: NewPassword
