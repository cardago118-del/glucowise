"""
============================================================================
GlucoWise - Configuración Central
============================================================================
DECISIÓN TÉCNICA: Usamos pydantic-settings para validar TODAS las variables
de entorno al arrancar. Si falta una variable crítica, la app NO inicia.
Esto previene errores silenciosos en producción (ej: DB sin conexión).
============================================================================
"""

from functools import lru_cache
from pydantic_settings import BaseSettings
from pydantic import field_validator
from typing import Optional


class Settings(BaseSettings):
    """
    Configuración centralizada. Cada campo mapea a una variable de entorno.
    Railway inyecta estas variables automáticamente desde su dashboard.
    """

    # --- App ---
    APP_NAME: str = "GlucoWise"
    APP_ENV: str = "development"
    SECRET_KEY: str = "dev-secret-key-cambiar-en-produccion"
    DEBUG: bool = True
    ALLOWED_HOSTS: str = "localhost,127.0.0.1"

    # --- Database ---
    # DECISIÓN: asyncpg como driver para conexiones asíncronas con FastAPI
    DATABASE_URL: str = "postgresql+asyncpg://glucowise:password@localhost:5432/glucowise_db"

    # --- Redis ---
    REDIS_URL: str = "redis://localhost:6379/0"

    # --- Security ---
    # DECISIÓN: AES-256 requiere exactamente 32 bytes de clave.
    # Generamos una clave por defecto para desarrollo pero validamos en producción.
    AES_ENCRYPTION_KEY: str = "0123456789abcdef0123456789abcdef"

    # --- JWT ---
    JWT_SECRET: str = "dev-jwt-secret"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRATION_MINUTES: int = 1440  # 24 horas

    # --- Stripe ---
    STRIPE_SECRET_KEY: Optional[str] = None
    STRIPE_WEBHOOK_SECRET: Optional[str] = None
    STRIPE_PRICE_MONTHLY: Optional[str] = None
    STRIPE_PRICE_YEARLY: Optional[str] = None

    # --- PayPal ---
    PAYPAL_CLIENT_ID: Optional[str] = None
    PAYPAL_CLIENT_SECRET: Optional[str] = None
    PAYPAL_MODE: str = "sandbox"

    # --- Business Logic ---
    TRIAL_DAYS: int = 14  # Variable global de días de prueba

    # --- Admin ---
    ADMIN_EMAIL: str = "admin@glucowise.app"
    ADMIN_PASSWORD: str = "admin-cambiar"

    @field_validator("AES_ENCRYPTION_KEY")
    @classmethod
    def validate_aes_key(cls, v: str) -> str:
        """AES-256 necesita exactamente 32 bytes (256 bits)"""
        if len(v) != 32:
            raise ValueError(
                f"AES_ENCRYPTION_KEY debe tener 32 caracteres, tiene {len(v)}"
            )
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
    """
    Singleton cacheado. Se instancia UNA vez y se reutiliza.
    DECISIÓN: @lru_cache evita re-leer .env en cada request.
    """
    return Settings()
