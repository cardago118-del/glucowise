"""
============================================================================
GlucoWise - Configuración de Base de Datos
============================================================================
DECISIÓN TÉCNICA: SQLAlchemy 2.0 con driver asyncpg para aprovechar
el event loop de FastAPI. Esto permite manejar cientos de conexiones
simultáneas sin bloquear el servidor (crucial para datos en tiempo real
de glucosa).

Pool de conexiones configurado para Railway (1 vCPU, 1GB RAM):
- pool_size=5: Conexiones permanentes abiertas
- max_overflow=10: Conexiones extra bajo carga
- pool_recycle=3600: Reciclar cada hora (evita timeouts de PostgreSQL)
============================================================================
"""

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import get_settings

settings = get_settings()

# Motor asíncrono con pool optimizado para Railway
engine = create_async_engine(
    settings.DATABASE_URL,
    echo=settings.DEBUG,          # SQL logging solo en desarrollo
    pool_size=5,
    max_overflow=10,
    pool_recycle=3600,
    pool_pre_ping=True,           # Verifica conexión antes de usar
)

# Fábrica de sesiones asíncronas
AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,       # Evita lazy loading accidental post-commit
)


class Base(DeclarativeBase):
    """
    Clase base para todos los modelos ORM.
    DECISIÓN: DeclarativeBase (SQLAlchemy 2.0) en vez de declarative_base()
    legacy, porque permite type hints nativos en las columnas.
    """
    pass


async def get_db() -> AsyncSession:
    """
    Dependency injection para FastAPI.
    Cada request obtiene su propia sesión con auto-cleanup.
    
    Uso en endpoints:
        @app.get("/")
        async def index(db: AsyncSession = Depends(get_db)):
            ...
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def init_db():
    """
    Crea todas las tablas en la base de datos.
    NOTA: En producción usar Alembic para migraciones incrementales.
    """
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def close_db():
    """Cierra el pool de conexiones al apagar la aplicación."""
    await engine.dispose()
