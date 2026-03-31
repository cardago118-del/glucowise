#!/usr/bin/env python3
"""
============================================================================
GlucoWise - Script de Inicialización de Base de Datos
============================================================================
Ejecutar: python scripts/init_db.py

Acciones:
1. Crea todas las tablas en PostgreSQL
2. Crea el usuario admin por defecto
3. Carga alimentos de ejemplo desde data/sample_foods.json
============================================================================
"""

import asyncio
import json
import sys
import os

# Agregar directorio raíz al path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.database import engine, Base, AsyncSessionLocal
from app.core.config import get_settings
from app.core.security import hash_password
from app.models.user import User, UserRole, MembershipStatus
from app.models.food import Food
from app.models.health import HealthSurvey, DailyLog, GlucoseReading, FoodEntry
from app.models.subscription import Subscription, ActivationKey, Payment

settings = get_settings()


async def create_tables():
    """Crea todas las tablas definidas en los modelos."""
    print("📦 Creando tablas en la base de datos...")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    print("✅ Tablas creadas exitosamente")


async def create_admin():
    """Crea el usuario administrador si no existe."""
    print("👤 Verificando usuario admin...")
    async with AsyncSessionLocal() as db:
        from sqlalchemy import select
        result = await db.execute(select(User).where(User.email == settings.ADMIN_EMAIL))
        existing = result.scalar_one_or_none()

        if existing:
            print(f"  → Admin ya existe: {settings.ADMIN_EMAIL}")
            return

        admin = User(
            email=settings.ADMIN_EMAIL,
            password_hash=hash_password(settings.ADMIN_PASSWORD),
            full_name="Administrador GlucoWise",
            role=UserRole.ADMIN,
            membership_status=MembershipStatus.ACTIVE,
            is_active=True,
            is_verified=True,
            has_completed_survey=True,
            has_completed_tour=True,
        )
        db.add(admin)
        await db.commit()
        print(f"  → Admin creado: {settings.ADMIN_EMAIL}")


async def load_sample_foods():
    """Carga alimentos de ejemplo desde el JSON."""
    print("🍎 Cargando alimentos de ejemplo...")
    
    json_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "data", "sample_foods.json"
    )
    
    if not os.path.exists(json_path):
        print("  → Archivo sample_foods.json no encontrado, saltando...")
        return

    with open(json_path, "r", encoding="utf-8") as f:
        foods_data = json.load(f)

    async with AsyncSessionLocal() as db:
        from sqlalchemy import select, func
        count = (await db.execute(select(func.count(Food.id)))).scalar()
        
        if count > 0:
            print(f"  → Ya existen {count} alimentos en la base de datos, saltando...")
            return

        loaded = 0
        for item in foods_data:
            food = Food.from_dict(item)
            food.created_by_admin = True
            db.add(food)
            loaded += 1

        await db.commit()
        print(f"  → {loaded} alimentos cargados exitosamente")


async def main():
    print("=" * 60)
    print("  GlucoWise - Inicialización de Base de Datos")
    print("=" * 60)
    print(f"  Entorno: {settings.APP_ENV}")
    print(f"  Database: {settings.DATABASE_URL[:50]}...")
    print("=" * 60)

    try:
        await create_tables()
        await create_admin()
        await load_sample_foods()
        
        print("\n" + "=" * 60)
        print("  ✅ Inicialización completada exitosamente")
        print("=" * 60)
        print(f"\n  Admin: {settings.ADMIN_EMAIL}")
        print(f"  Password: {settings.ADMIN_PASSWORD}")
        print(f"  Días de trial: {settings.TRIAL_DAYS}")
        print(f"\n  Ejecutar: uvicorn app.main:app --reload")
        
    except Exception as e:
        print(f"\n❌ Error durante la inicialización: {e}")
        print("  Verifica que PostgreSQL esté corriendo y las credenciales sean correctas.")
        sys.exit(1)
    
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
