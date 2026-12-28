"""Каждый процесс читает только нужные ему параметры и секреты."""

from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, PostgresDsn, RedisDsn, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class DatabaseSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file="../.env", extra="ignore", hide_input_in_errors=True
    )
    database_url: PostgresDsn = Field(repr=False)


class FileSettings(DatabaseSettings):
    redis_url: RedisDsn = Field(repr=False)
    upload_dir: str = "/uploads"


class EventSettings(DatabaseSettings):
    events_redis_url: RedisDsn = Field(repr=False)

    @field_validator("events_redis_url")
    @classmethod
    def validate_events(cls, url: RedisDsn) -> RedisDsn:
        if url.scheme != "rediss" and url.host != "events-redis":
            raise ValueError("Для внешнего Redis требуется TLS")
        return url


class RouterSettings(DatabaseSettings):
    router_base_url: str = "http://router-stub:8000"
    router_token: str = Field(min_length=32, repr=False)
    router_submit_wait_seconds: int = Field(default=60, gt=0, le=86400)

    @field_validator("router_base_url")
    @classmethod
    def validate_router(cls, value: str) -> str:
        if not value or value == "http://router-stub:8000":
            return "http://router-stub:8000"
        url = urlsplit(value)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username is not None
            or url.query
            or url.fragment
            or url.port == 0
        ):
            raise ValueError("Укажите адрес Router с HTTPS без учётных данных и параметров")
        return value.rstrip("/")


class Settings(FileSettings, RouterSettings):
    public_origin: str
    # Uvicorn учитывает и текущее соединение. При лимите 1 даже первый запрос получит 503.
    uvicorn_limit_concurrency: int | None = Field(default=None, ge=2)
    demo: Literal["true", "false"] = "false"
    local_docs: bool = False
    cursor_key: str = Field(min_length=32, repr=False)
    payload_hmac_key: str = Field(min_length=32, repr=False)

    payload_hmac_version: int = Field(default=1, ge=1, le=2147483647)
    payload_hmac_previous_keys: dict[int, str] | None = Field(default=None, repr=False)

    @model_validator(mode="after")
    def check_keys(self) -> Self:
        for version, key in (self.payload_hmac_previous_keys or {}).items():
            if not 0 < version < self.payload_hmac_version or len(key) < 32:
                raise ValueError("Проверьте версии и длину предыдущих ключей HMAC")
        return self

    @field_validator("public_origin")
    @classmethod
    def validate_origin(cls, value: str) -> str:
        url = urlsplit(value)
        if (
            not url.hostname
            or url.username is not None
            or value != f"https://{url.netloc}"
            or url.port == 0
        ):
            raise ValueError("Нужен HTTPS Origin без пути")
        return value
