from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
import os
from pathlib import Path

_PACKAGE_ROOT = Path(__file__).resolve().parents[2]

class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="DLP_",
        extra="ignore",
    )

    service_token: str = Field(default="", description="Bearer token for service auth")
    service_principal: str = Field(default="router")

    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_db: int = 0
    redis_password: str | None = None

    result_ttl_seconds: int = 1800
    tombstone_ttl_seconds: int = 600

    max_fragments: int = 100
    max_total_bytes: int = 1_000_000
    max_fragment_bytes: int = 100_000

    # worker
    worker_max_jobs: int = Field(default_factory=lambda: os.cpu_count() or 4)
    worker_job_timeout: int = 120  # секунд на одну задачу
    worker_max_tries: int = 1  # без ретраев, пока движок — заглушка
    worker_keep_result: int = 60  # ARQ-результаты живут 60с (для отладки)
    worker_poll_delay: float = 0.1

    blacklist_path: Path = _PACKAGE_ROOT / "config" / "blacklist.yaml"


@lru_cache
def get_settings() -> Settings:
    return Settings()