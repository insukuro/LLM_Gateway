from pydantic import Field, SecretStr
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
    DLP_SERVICE_TOKEN: str | None = Field(default=None, repr=False)
    DLP_CLIENT_ID: str = "router"
    DLP_CLIENT_TOKENS: SecretStr | None = None
    DLP_HMAC_KEY: SecretStr | None = None
    DLP_RESULT_TTL_SECONDS: int = Field(default=1800, gt=0)
    DLP_TOMBSTONE_TTL_SECONDS: int = Field(default=86400, gt=0)
    DLP_PROCESSING_TIMEOUT_SECONDS: float = Field(default=18, gt=0, le=18)
    DLP_QUEUE_SIZE: int = Field(default=32, gt=0)
    DLP_WORKERS: int = Field(default=4, gt=0)
    DLP_MAX_REQUEST_BYTES: int = Field(default=1_048_576, gt=0)
    DLP_PERSON_MODEL: str = "ru_core_news_sm"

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
