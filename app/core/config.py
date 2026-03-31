"""
============================================================================
GlucoWise - Configuración Central
============================================================================
"""
from functools import lru_cache
from pydantic_settings import BaseSettings
from pydantic import field_validator
from typing import Optional


class Settings(BaseSettings):
    # --- App ---
    APP_NAME: str = "GlucoWise"
    APP_ENV: str = "development"
    SECRET_KEY: str = "dev-secret-key"
    DEBUG: bool = True
    ALLOWED_HOSTS: str = "localhost,127.0.0.1"
    APP_BASE_URL: str = "http://localhost:8000"

    # --- Database ---
    DATABASE_URL: str = "postgresql+asyncpg://glucowise:password@localhost:5432/glucowise_db"

    # --- Redis ---
    REDIS_URL: str = "redis://localhost:6379/0"

    # --- Security ---
    AES_ENCRYPTION_KEY: str = "0123456789abcdef0123456789abcdef"

    # --- JWT ---
    JWT_SECRET: str = "dev-jwt-secret"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRATION_MINUTES: int = 1440

    # --- Email ---
    MAIL_SERVER: str = "mail.godmail.com.mx"
    MAIL_PORT: int = 465
    MAIL_USE_SSL: bool = True
    MAIL_USE_TLS: bool = False
    MAIL_USERNAME: str = "bot@godmail.com.mx"
    MAIL_PASSWORD: str = ""
    MAIL_FROM_NAME: str = "GlucoWise"

    # --- Stripe ---
    STRIPE_SECRET_KEY: Optional[str] = None
    STRIPE_PUBLISHABLE_KEY: Optional[str] = None
    STRIPE_WEBHOOK_SECRET: Optional[str] = None
    STRIPE_PRICE_ID: Optional[str] = None        # price_1TBSu9K6Ly06tFOureAi2nlA

    # --- PayPal ---
    PAYPAL_CLIENT_ID: Optional[str] = None
    PAYPAL_CLIENT_SECRET: Optional[str] = None
    PAYPAL_MODE: str = "live"                    # "sandbox" | "live"

    # --- Business Logic ---
    TRIAL_DAYS: int = 14

    # --- Admin ---
    ADMIN_EMAIL: str = "admin@glucowise.app"
    ADMIN_PASSWORD: str = "admin-cambiar"

    @field_validator("AES_ENCRYPTION_KEY")
    @classmethod
    def validate_aes_key(cls, v: str) -> str:
        if len(v) != 32:
            raise ValueError(f"AES_ENCRYPTION_KEY debe tener 32 caracteres, tiene {len(v)}")
        return v

    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        case_sensitive = True


@lru_cache()
def get_settings() -> Settings:
    return Settings()
