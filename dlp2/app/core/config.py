from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "AI Gateway - DLP 2 Service"
    ENVIRONMENT: str = "local"
    LOG_LEVEL: str = "INFO"
    DLP_SERVICE_TOKEN: str | None = None
    DLP_DATABASE_PATH: str = "data/tasks.sqlite3"
    DLP_RESULT_TTL_SECONDS: int = 1800

    # Включение/выключение детекторов
    DLP_DETECT_EMAIL: bool = True
    DLP_DETECT_PHONE: bool = True


settings = Settings()