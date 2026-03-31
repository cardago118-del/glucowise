"""
============================================================================
GlucoWise - API de Administración
============================================================================
Endpoints protegidos con require_admin:
- CRUD de Alimentos (individual + importación/exportación JSON masiva)
- Generador de Keys de Activación
- Visor de Usuarios con filtros
- Control de Trial (variable global de días)
============================================================================
"""

import json
from datetime import datetime, timezone
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Query
from pydantic import BaseModel
from sqlalchemy import select, func, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.config import get_settings
from app.core.security import generate_activation_key, generate_batch_keys
from app.api.auth import require_admin
from app.models.user import User, MembershipStatus
from app.models.food import Food
from app.models.subscription import ActivationKey, PlanType, Subscription
from app.models.health import HealthSurvey

router = APIRouter(prefix="/api/admin", tags=["admin"])
settings = get_settings()


# ============================================================================
# SCHEMAS
# ============================================================================

class FoodCreateRequest(BaseModel):
    name: str
    category: Optional[str] = None
    serving_description: Optional[str] = None
    carbs_g: float
    fiber_g: float = 0.0
    fat_g: float = 0.0
    protein_g: float = 0.0
    calories: Optional[float] = None
    glycemic_index: Optional[int] = None
    image_url: Optional[str] = None


class KeyGenerateRequest(BaseModel):
    plan: str = "MONTHLY"
    duration_days: int = 30
    count: int = 1
    batch_label: Optional[str] = None


class TrialUpdateRequest(BaseModel):
    days: int


# ============================================================================
# GESTIÓN DE ALIMENTOS
# ============================================================================

@router.post("/foods")
async def create_food(
    data: FoodCreateRequest,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Crea un alimento individual en el catálogo."""
    food = Food(
        name=data.name,
        category=data.category,
        serving_description=data.serving_description,
        carbs_g=data.carbs_g,
        fiber_g=data.fiber_g,
        fat_g=data.fat_g,
        protein_g=data.protein_g,
        calories=data.calories,
        glycemic_index=data.glycemic_index,
        image_url=data.image_url,
        created_by_admin=True,
    )
    db.add(food)
    await db.commit()
    return {"message": "Alimento creado", "id": food.id}


@router.put("/foods/{food_id}")
async def update_food(
    food_id: int,
    data: FoodCreateRequest,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Actualiza un alimento existente."""
    food = await db.get(Food, food_id)
    if not food:
        raise HTTPException(status_code=404, detail="Alimento no encontrado")

    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(food, field, value)
    await db.commit()
    return {"message": "Alimento actualizado"}


@router.delete("/foods/{food_id}")
async def delete_food(
    food_id: int,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Desactiva un alimento (soft delete)."""
    food = await db.get(Food, food_id)
    if not food:
        raise HTTPException(status_code=404, detail="Alimento no encontrado")
    food.is_active = False
    await db.commit()
    return {"message": "Alimento desactivado"}


@router.post("/foods/import")
async def import_foods_json(
    file: UploadFile = File(...),
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """
    Importación masiva de alimentos desde archivo JSON.
    Estructura esperada: [{id, nombre, carbs, fibra, grasas, proteinas, IG, url_imagen}]
    """
    try:
        content = await file.read()
        foods_data = json.loads(content)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="Archivo JSON inválido")

    if not isinstance(foods_data, list):
        raise HTTPException(status_code=400, detail="Se esperaba una lista de alimentos")

    created = 0
    errors = []
    for i, item in enumerate(foods_data):
        try:
            food = Food.from_dict(item)
            food.created_by_admin = True
            db.add(food)
            created += 1
        except Exception as e:
            errors.append({"index": i, "error": str(e)})

    await db.commit()
    return {
        "message": f"{created} alimentos importados",
        "errors": errors[:10],
        "total_errors": len(errors),
    }


@router.get("/foods/export")
async def export_foods_json(
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Exportación masiva de alimentos en formato JSON."""
    result = await db.execute(
        select(Food).where(Food.is_active == True).order_by(Food.name)
    )
    foods = result.scalars().all()
    return [f.to_dict() for f in foods]


@router.get("/foods")
async def list_foods(
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=10, le=200),
    search: Optional[str] = None,
    category: Optional[str] = None,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Lista paginada de alimentos con filtros."""
    query = select(Food).where(Food.is_active == True)
    if search:
        query = query.where(Food.name.ilike(f"%{search}%"))
    if category:
        query = query.where(Food.category == category)

    # Contar total
    count_query = select(func.count()).select_from(query.subquery())
    total = (await db.execute(count_query)).scalar()

    # Paginar
    query = query.offset((page - 1) * per_page).limit(per_page).order_by(Food.name)
    result = await db.execute(query)
    foods = result.scalars().all()

    return {
        "total": total,
        "page": page,
        "per_page": per_page,
        "foods": [f.to_dict() for f in foods],
    }


# ============================================================================
# GENERADOR DE KEYS DE ACTIVACIÓN
# ============================================================================

@router.post("/keys/generate")
async def generate_keys(
    data: KeyGenerateRequest,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Genera lotes de códigos de activación."""
    plan_map = {"MONTHLY": PlanType.MONTHLY, "YEARLY": PlanType.YEARLY, "LIFETIME": PlanType.LIFETIME}
    plan_type = plan_map.get(data.plan.upper(), PlanType.MONTHLY)

    keys = generate_batch_keys(data.plan, data.duration_days, data.count)
    batch_id = f"BATCH-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"

    for key_str in keys:
        key = ActivationKey(
            key=key_str,
            plan=plan_type,
            duration_days=data.duration_days,
            created_by=admin.email,
            batch_id=batch_id,
        )
        db.add(key)

    await db.commit()
    return {"keys": keys, "batch_id": batch_id, "count": len(keys)}


@router.get("/keys")
async def list_keys(
    used: Optional[bool] = None,
    batch_id: Optional[str] = None,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Lista los códigos de activación con filtros."""
    query = select(ActivationKey)
    if used is not None:
        query = query.where(ActivationKey.is_used == used)
    if batch_id:
        query = query.where(ActivationKey.batch_id == batch_id)

    result = await db.execute(query.order_by(ActivationKey.created_at.desc()).limit(100))
    keys = result.scalars().all()
    return [
        {
            "key": k.key,
            "plan": k.plan.value,
            "duration_days": k.duration_days,
            "is_used": k.is_used,
            "used_by": k.used_by_user_id,
            "batch_id": k.batch_id,
            "created_at": k.created_at.isoformat(),
        }
        for k in keys
    ]


# ============================================================================
# CONTROL DE TRIAL
# ============================================================================

@router.get("/trial-days")
async def get_trial_days(admin: User = Depends(require_admin)):
    """Obtiene los días de prueba actuales."""
    return {"trial_days": settings.TRIAL_DAYS}


@router.put("/trial-days")
async def update_trial_days(
    data: TrialUpdateRequest,
    admin: User = Depends(require_admin),
):
    """
    Actualiza la variable global de días de prueba.
    NOTA: En producción esto actualizaría una variable en Redis/DB.
    Aquí modificamos el singleton de settings para la sesión actual.
    """
    settings.TRIAL_DAYS = data.days
    return {"message": f"Días de prueba actualizados a {data.days}", "trial_days": data.days}


# ============================================================================
# VISOR DE USUARIOS
# ============================================================================

@router.get("/users")
async def list_users(
    page: int = Query(1, ge=1),
    per_page: int = Query(25, ge=10, le=100),
    membership: Optional[str] = None,
    diabetes_type: Optional[str] = None,
    search: Optional[str] = None,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """
    Visor de usuarios con filtros por membresía y estado de salud.
    DECISIÓN: Los datos médicos NO se exponen aquí. Solo metadata de cuenta.
    """
    query = select(User).where(User.role == "user")

    if membership:
        query = query.where(User.membership_status == MembershipStatus(membership))
    if search:
        query = query.where(
            (User.email.ilike(f"%{search}%")) | (User.full_name.ilike(f"%{search}%"))
        )

    # Total
    count_q = select(func.count()).select_from(query.subquery())
    total = (await db.execute(count_q)).scalar()

    # Paginar
    query = query.offset((page - 1) * per_page).limit(per_page).order_by(User.created_at.desc())
    result = await db.execute(query)
    users = result.scalars().all()

    # Si hay filtro de diabetes_type, filtrar post-query
    user_list = []
    for u in users:
        user_data = {
            "id": u.id,
            "email": u.email,
            "full_name": u.full_name,
            "membership": u.membership_status.value,
            "is_active": u.is_active,
            "has_survey": u.has_completed_survey,
            "created_at": u.created_at.isoformat() if u.created_at else None,
            "trial_ends": u.trial_ends_at.isoformat() if u.trial_ends_at else None,
        }
        user_list.append(user_data)

    return {
        "total": total,
        "page": page,
        "per_page": per_page,
        "users": user_list,
    }


@router.get("/stats")
async def get_admin_stats(
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Estadísticas generales del dashboard admin."""
    total_users = (await db.execute(select(func.count(User.id)))).scalar()
    active_subs = (
        await db.execute(
            select(func.count(Subscription.id)).where(Subscription.is_active == True)
        )
    ).scalar()
    total_foods = (
        await db.execute(
            select(func.count(Food.id)).where(Food.is_active == True)
        )
    ).scalar()
    unused_keys = (
        await db.execute(
            select(func.count(ActivationKey.id)).where(ActivationKey.is_used == False)
        )
    ).scalar()

    # Usuarios por membresía
    membership_stats = {}
    for status in MembershipStatus:
        count = (
            await db.execute(
                select(func.count(User.id)).where(User.membership_status == status)
            )
        ).scalar()
        membership_stats[status.value] = count

    return {
        "total_users": total_users,
        "active_subscriptions": active_subs,
        "total_foods": total_foods,
        "unused_keys": unused_keys,
        "membership_breakdown": membership_stats,
        "trial_days": settings.TRIAL_DAYS,
    }
