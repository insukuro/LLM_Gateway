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


    DLP_DETECT_CARD: bool = True
    DLP_DETECT_SNILS: bool = True
    DLP_DETECT_INN: bool = True
    DLP_DETECT_OGRNIP: bool = True

    DLP_DETECT_MHI_NUMBER: bool = True
    DLP_DETECT_BANK_ACCOUNT: bool = True
    DLP_DETECT_IP_ADDRESS: bool = True
    DLP_DETECT_MAC_ADDRESS: bool = True
    DLP_DETECT_VIN: bool = True
    DLP_DETECT_API_KEY: bool = True
    DLP_API_KEY_PREFIXES: list[str] = ["sk-", "pk_", "AKIA", "ghp_"]


settings = Settings()