from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import (
    Field,
    SecretStr,
    field_validator,
)

from pydantic_settings import (
    BaseSettings,
    SettingsConfigDict,
)

from sqlalchemy.engine import URL


# ==================================================
# PROJECT PATHS
# ==================================================

PROJECT_ROOT = Path(__file__).resolve().parents[3]

ENV_FILE = PROJECT_ROOT / ".env"


# ==================================================
# APPLICATION SETTINGS
# ==================================================

class Settings(BaseSettings):

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="forbid",
        hide_input_in_errors=True,
        validate_default=True,
    )

    # ==================================================
    # APPLICATION CONFIGURATION
    # ==================================================

    app_name: str = "MediAgent Hospital AI"

    app_version: str = "0.1.0"

    app_env: Literal["local"] = "local"

    app_host: Literal["127.0.0.1"] = "127.0.0.1"

    app_port: int = Field(
        default=8001,
        ge=1024,
        le=65535,
    )

    debug: bool = False

    log_level: Literal[
        "DEBUG",
        "INFO",
        "WARNING",
        "ERROR",
    ] = "INFO"

    # ==================================================
    # POC SAFETY CONFIGURATION
    # ==================================================

    poc_mode: bool = True

    synthetic_data_only: bool = True

    # ==================================================
    # EXTERNAL AI TRACING - DISABLED
    # ==================================================

    langsmith_tracing: bool = False

    langchain_tracing_v2: bool = False

    # ==================================================
    # POSTGRESQL DATABASE
    # ==================================================

    db_host: Literal[
        "127.0.0.1",
        "localhost",
    ] = "127.0.0.1"

    db_port: int = Field(
        default=5433,
        ge=1,
        le=65535,
    )

    db_name: str = "mediagent_hospital"

    db_user: str = "mediagent"

    db_password: SecretStr

    db_pool_size: int = Field(
        default=5,
        ge=1,
        le=20,
    )

    db_max_overflow: int = Field(
        default=5,
        ge=0,
        le=20,
    )

    db_pool_timeout: int = Field(
        default=30,
        ge=1,
    )

    db_pool_recycle: int = Field(
        default=1800,
        ge=60,
    )

    db_connect_timeout: int = Field(
        default=5,
        ge=1,
        le=30,
    )

    # ==================================================
    # LOCAL LLM CONFIGURATION
    # ==================================================

    llm_provider: Literal["ollama"] = "ollama"

    ollama_base_url: str = (
        "http://127.0.0.1:11434"
    )

    ollama_model: str = "qwen3:4b"

    llm_temperature: float = Field(
        default=0.1,
        ge=0,
        le=1,
    )

    llm_max_tokens: int = Field(
        default=1024,
        ge=64,
        le=4096,
    )

    llm_context_length: int = Field(
        default=4096,
        ge=1024,
        le=32768,
    )

    llm_timeout_seconds: int = Field(
        default=180,
        ge=10,
        le=600,
    )

    llm_keep_alive: str = "5m"

    # ==================================================
    # FRONTEND CONFIGURATION
    # ==================================================

    frontend_url: str = (
        "http://127.0.0.1:5173"
    )

    # ==================================================
    # HOSPITAL CONFIGURATION
    # ==================================================

    hospital_name: str = (
        "MediAgent Demo Hospital"
    )

    hospital_timezone: str = "Asia/Kolkata"

    default_language: str = "en"

    supported_languages: str = "en,ta"

    # ==================================================
    # POC SAFETY VALIDATORS
    # ==================================================

    @field_validator(
        "poc_mode",
        "synthetic_data_only",
    )
    @classmethod
    def enforce_poc_mode(
        cls,
        value: bool,
    ) -> bool:

        if not value:

            raise ValueError(
                "POC mode and synthetic data restrictions "
                "must remain enabled."
            )

        return value

    # ==================================================
    # DEBUG AND TRACING VALIDATORS
    # ==================================================

    @field_validator(
        "debug",
        "langsmith_tracing",
        "langchain_tracing_v2",
    )
    @classmethod
    def enforce_disabled_features(
        cls,
        value: bool,
    ) -> bool:

        if value:

            raise ValueError(
                "Debug mode and external AI tracing "
                "must remain disabled."
            )

        return value

    # ==================================================
    # DATABASE PASSWORD VALIDATION
    # ==================================================

    @field_validator("db_password")
    @classmethod
    def validate_database_password(
        cls,
        value: SecretStr,
    ) -> SecretStr:

        if not value.get_secret_value().strip():

            raise ValueError(
                "Database password cannot be empty."
            )

        return value

    # ==================================================
    # LOCAL OLLAMA URL VALIDATION
    # ==================================================

    @field_validator("ollama_base_url")
    @classmethod
    def validate_ollama_url(
        cls,
        value: str,
    ) -> str:

        value = value.strip().rstrip("/")

        allowed_urls = {

            "http://127.0.0.1:11434",

            "http://localhost:11434",
        }

        if value not in allowed_urls:

            raise ValueError(
                "Only local Ollama endpoints "
                "are permitted."
            )

        return value

    # ==================================================
    # LOCAL MODEL VALIDATION
    # ==================================================

    @field_validator("ollama_model")
    @classmethod
    def validate_model(
        cls,
        value: str,
    ) -> str:

        value = value.strip()

        if not value:

            raise ValueError(
                "A local Ollama model is required."
            )

        if "cloud" in value.lower():

            raise ValueError(
                "Cloud model identifiers "
                "are not permitted."
            )

        return value

    # ==================================================
    # FRONTEND URL VALIDATION
    # ==================================================

    @field_validator("frontend_url")
    @classmethod
    def validate_frontend_url(
        cls,
        value: str,
    ) -> str:

        value = value.strip().rstrip("/")

        allowed_origins = {

            "http://127.0.0.1:5173",

            "http://localhost:5173",
        }

        if value not in allowed_origins:

            raise ValueError(
                "Only local frontend origins "
                "are permitted."
            )

        return value

    # ==================================================
    # COMPUTED DATABASE CONFIGURATION
    # ==================================================

    @property
    def database_url(self) -> URL:

        return URL.create(

            drivername="postgresql+psycopg",

            username=self.db_user,

            password=(
                self.db_password.get_secret_value()
            ),

            host=self.db_host,

            port=self.db_port,

            database=self.db_name,
        )

    # ==================================================
    # SUPPORTED LANGUAGE CONFIGURATION
    # ==================================================

    @property
    def language_list(self) -> list[str]:

        return [

            language.strip()

            for language in self.supported_languages.split(",")

            if language.strip()
        ]


# ==================================================
# SETTINGS SINGLETON
# ==================================================

@lru_cache(maxsize=1)
def get_settings() -> Settings:

    return Settings()


# ==================================================
# GLOBAL APPLICATION SETTINGS
# ==================================================

settings = get_settings()