from pydantic import Field, SecretStr, field_validator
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
    DLP_MAX_REQUEST_BYTES: int = Field(default=1_048_576, ge=524_288)
    DLP_MAX_FRAGMENTS: int = Field(default=100, ge=25)
    DLP_MAX_TEXT_BYTES: int = Field(default=65_536, ge=65_536)
    DLP_TLS_CERT_FILE: str | None = None
    DLP_TLS_KEY_FILE: str | None = Field(default=None, repr=False)
    DLP_TLS_KEY_PASSWORD: SecretStr | None = None
    DLP_TLS_CA_FILE: str | None = None
    DLP_TLS_SERVER_NAME: str | None = None
    DLP_HTTPS_PORT: int = Field(default=443, ge=1, le=65535)
    DLP_PERSON_MODEL: str = "ru_core_news_sm"
    DLP_DETECT_PERSON: bool = False
    DLP_DETECT_ADDRESS: bool = False
    DLP_PERSON_CONTEXT_WORDS: list[str] = ["фио", "гражданин", "гражданка", "директор"]
    DLP_ADDRESS_STREET_MARKERS: list[str] = ["ул", "улица", "проспект", "пр", "пр-т", "переулок", "пер", "шоссе", "мкр", "микрорайон", "наб", "набережная"]
    DLP_ADDRESS_HOUSE_MARKERS: list[str] = ["д", "дом"]
    DLP_ADDRESS_APARTMENT_MARKERS: list[str] = ["кв", "квартира"]
    DLP_ADDRESS_CITY_MARKERS: list[str] = ["г", "город"]
    DLP_ADDRESS_CITIES: list[str] = [
        "москва", "санкт-петербург", "казань", "новосибирск", "екатеринбург",
        "нижний новгород", "самара", "омск", "уфа", "пермь", "ростов-на-дону",
        "краснодар", "воронеж", "волгоград", "челябинск",
    ]
    DLP_ADDRESS_MAX_STREET_WORDS: int = Field(default=5, ge=1, le=12)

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

    DLP_API_KEY_PREFIXES: list[str] = ["sk-", "pk_", "AKIA", "ghp_", "github_pat_", "xoxb-"]

    # --- Задача 1023: настройки детекторов по ключевым словам ---

    # Размер окна поиска ключевых слов в символах.
    DLP_KEYWORD_WINDOW: int = Field(default=40, ge=0)

    # Ключевые слова документов, дат и учётных данных.
    DLP_KEYWORDS: dict[str, tuple[str, ...]] = {
        "internal_passport": (
            "паспорт",
            "паспорта",
            "паспорту",
            "паспортом",
            "паспорте",
            "паспортов",
            "паспортам",
            "паспортами",
            "паспортах",
            "паспортные данные",
            "паспортных данных",
            "паспортным данным",
            "паспортными данными",
            "пасп",
            "паспорт рф",
            "паспорт гражданина",
        ),
        "international_passport": (
            "загранпаспорт",
            "загранпаспорта",
            "загранпаспорту",
            "загранпаспортом",
            "загранпаспорте",
            "загранпаспортов",
            "загран",
            "заграничный паспорт",
            "заграничного паспорта",
            "заграничному паспорту",
            "заграничным паспортом",
            "заграничном паспорте",
            "заграничные паспорта",
            "заграничных паспортов",
            "загран паспорт",
            "foreign passport",
        ),
        "driving_license": (
            "водительское удостоверение",
            "водительского удостоверения",
            "водительскому удостоверению",
            "водительским удостоверением",
            "водительские права",
            "водительских прав",
            "водительскими правами",
            "в/у",
            "ву",
            "driver license",
            "driver's license",
            "driving licence",
            "driving license",
        ),
        "login": (
            "логин",
            "login",
            "username",
            "user name",
        ),
        "password": (
            "пароль",
            "password",
            "passwd",
            "pwd",
        ),
        "date_birth": (
            "дата рождения",
            "дату рождения",
            "даты рождения",
            "дате рождения",
            "датой рождения",
            "день рождения",
            "дня рождения",
            "дню рождения",
            "днём рождения",
            "днем рождения",
            "д.р.",
            "д. р.",
            "родился",
            "родилась",
            "рожден",
            "рождён",
            "рождена",
            "dob",
            "date of birth",
        ),
        "birth_certificate": (
            "свидетельство о рождении",
            "свидетельства о рождении",
            "свидетельстве о рождении",
            "свидетельству о рождении",
            "свидетельством о рождении",
            "свид. о рожд",
        ),
        "military_id": (
            "военный билет",
            "военного билета",
            "военном билете",
            "военному билету",
            "военным билетом",
            "военник",
            "воен. билет",
        ),
        "vehicle_sts": (
            "стс",
            "свидетельство о регистрации тс",
            "свидетельства о регистрации тс",
            "свидетельству о регистрации тс",
            "свидетельством о регистрации тс",
            "свидетельстве о регистрации тс",
            "свидетельство о регистрации транспортного средства",
            "сор тс",
        ),
        "vehicle_pts": (
            "птс",
            "паспорт тс",
            "паспорта тс",
            "паспорту тс",
            "паспортом тс",
            "паспорте тс",
            "паспорт транспортного средства",
        ),
        "mtpl": (
            "осаго",
            "полис осаго",
            "полиса осаго",
        ),
        "employment_book": (
            "трудовая книжка",
            "трудовой книжки",
            "трудовой книжке",
            "трудовую книжку",
            "трудовой книжкой",
            "тк №",
        ),
    }
    @field_validator("DLP_KEYWORDS")
    @classmethod
    def merge_keywords(
        cls,
        value: dict[str, tuple[str, ...]],
    ) -> dict[str, tuple[str, ...]]:
        """Сохраняет стандартные словари при частичном переопределении."""
        defaults = cls.model_fields["DLP_KEYWORDS"].default

        return {**defaults, **value}

    # Очередь 1 — документы / учётные данные / даты
    DLP_DETECT_INTERNAL_PASSPORT: bool = True
    DLP_DETECT_INTERNATIONAL_PASSPORT: bool = True
    DLP_DETECT_DRIVING_LICENSE: bool = True
    DLP_DETECT_LOGIN: bool = True
    DLP_DETECT_PASSWORD: bool = True
    DLP_DETECT_DATE: bool = True
    DLP_DATE_ALL_DATES: bool = False

    # Очередь 2 — по умолчанию выключены
    DLP_DETECT_BIRTH_CERTIFICATE: bool = False
    DLP_DETECT_MILITARY_ID: bool = False
    DLP_DETECT_VEHICLE_STS: bool = False
    DLP_DETECT_VEHICLE_PTS: bool = False
    DLP_DETECT_MTPL: bool = False
    DLP_DETECT_EMPLOYMENT_BOOK: bool = False


settings = Settings()
