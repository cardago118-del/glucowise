"""
============================================================================
GlucoWise - API de Salud (Registros Diarios, Glucosa, Alimentos)
============================================================================
DECISIÓN: Cada endpoint valida el ownership (user_id) para que un usuario
NUNCA pueda acceder a datos de otro. Esto es crítico en Health-Tech.
============================================================================
"""

from datetime import datetime, date, timedelta, timezone
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException, status, Query
from pydantic import BaseModel, field_validator
from sqlalchemy import select, and_, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import encrypt_health_data, decrypt_health_data
from app.api.auth import get_current_user
from app.models.user import User
from app.models.health import (
    HealthSurvey, DailyLog, GlucoseReading, FoodEntry,
    DiabetesType, ActivityLevel, ReadingType, MealType,
)
from app.models.food import Food
from app.ml.engine import (
    analyze_food_glucose_trends,
    auto_label_foods,
    check_digestive_adjustment,
    estimate_hba1c,
    generate_compensation_tips,
    generate_medical_report_data,
)

router = APIRouter(prefix="/api/health", tags=["health"])


# ============================================================================
# SCHEMAS
# ============================================================================

class HealthSurveyRequest(BaseModel):
    weight_kg: float
    height_cm: Optional[float] = None
    diabetes_type: str
    years_diagnosed: Optional[int] = None
    activity_level: str
    sleep_quality: int
    stress_level: int
    constipation_frequency: int
    known_insulin_sensitivity: Optional[float] = None
    uses_insulin_pump: bool = False
    uses_cgm: bool = False
    medications: Optional[list] = None

    @field_validator("sleep_quality", "stress_level")
    @classmethod
    def validate_scale(cls, v):
        if not 1 <= v <= 10:
            raise ValueError("Debe estar entre 1 y 10")
        return v

    @field_validator("constipation_frequency")
    @classmethod
    def validate_constipation(cls, v):
        if not 0 <= v <= 3:
            raise ValueError("Debe estar entre 0 (nunca) y 3 (crónico)")
        return v


class GlucoseReadingRequest(BaseModel):
    value_mg_dl: float
    reading_type: str
    meal_context: Optional[str] = None
    linked_food_entry_id: Optional[int] = None
    reading_time: Optional[datetime] = None
    notes: Optional[str] = None

    @field_validator("value_mg_dl")
    @classmethod
    def validate_glucose(cls, v):
        if not 20 <= v <= 600:
            raise ValueError("Valor de glucosa fuera de rango clínico (20-600 mg/dL)")
        return v


class FoodEntryRequest(BaseModel):
    food_id: Optional[int] = None
    custom_food_name: Optional[str] = None
    portion_size: float = 1.0
    carbs_g: float
    fiber_g: Optional[float] = None
    fat_g: Optional[float] = None
    protein_g: Optional[float] = None
    glycemic_index: Optional[int] = None
    insulin_units: Optional[float] = None
    meal_type: str
    eaten_at: Optional[datetime] = None
    cravings_notes: Optional[str] = None
    is_craving: bool = False


class EmergencyContactRequest(BaseModel):
    name: str
    phone: str
    relationship_type: Optional[str] = None
    priority: int = 1


# ============================================================================
# ENCUESTA DE SALUD
# ============================================================================

@router.post("/survey")
async def submit_health_survey(
    data: HealthSurveyRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Registra la encuesta de salud inicial o periódica (cada 30 días).
    Los medicamentos se encriptan con AES-256-GCM antes de almacenarse.
    """
    # Verificar si es encuesta inicial
    existing = await db.execute(
        select(HealthSurvey).where(HealthSurvey.user_id == user.id)
    )
    is_initial = existing.scalar_one_or_none() is None

    # Encriptar medicamentos si los hay
    encrypted_meds = None
    if data.medications:
        encrypted_meds = encrypt_health_data(data.medications)

    survey = HealthSurvey(
        user_id=user.id,
        weight_kg=data.weight_kg,
        height_cm=data.height_cm,
        diabetes_type=DiabetesType(data.diabetes_type),
        years_diagnosed=data.years_diagnosed,
        activity_level=ActivityLevel(data.activity_level),
        sleep_quality=data.sleep_quality,
        stress_level=data.stress_level,
        constipation_frequency=data.constipation_frequency,
        known_insulin_sensitivity=data.known_insulin_sensitivity,
        uses_insulin_pump=data.uses_insulin_pump,
        uses_cgm=data.uses_cgm,
        encrypted_medications=encrypted_meds,
        is_initial=is_initial,
    )
    db.add(survey)

    # Marcar encuesta como completada en el usuario
    user.has_completed_survey = True
    await db.commit()

    return {
        "message": "Encuesta registrada exitosamente",
        "is_initial": is_initial,
        "survey_id": survey.id,
    }


@router.get("/survey/latest")
async def get_latest_survey(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Obtiene la última encuesta de salud del usuario."""
    result = await db.execute(
        select(HealthSurvey)
        .where(HealthSurvey.user_id == user.id)
        .order_by(HealthSurvey.created_at.desc())
        .limit(1)
    )
    survey = result.scalar_one_or_none()
    if not survey:
        raise HTTPException(status_code=404, detail="No hay encuesta registrada")

    return {
        "id": survey.id,
        "weight_kg": survey.weight_kg,
        "height_cm": survey.height_cm,
        "diabetes_type": survey.diabetes_type.value,
        "activity_level": survey.activity_level.value,
        "sleep_quality": survey.sleep_quality,
        "stress_level": survey.stress_level,
        "constipation_frequency": survey.constipation_frequency,
        "survey_date": survey.survey_date.isoformat(),
    }


# ============================================================================
# REGISTROS DIARIOS
# ============================================================================

@router.get("/daily-log")
async def get_or_create_daily_log(
    log_date: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Obtiene o crea el registro diario. Si no existe para la fecha,
    lo crea automáticamente (patrón "get_or_create").
    """
    target_date = date.fromisoformat(log_date) if log_date else date.today()

    result = await db.execute(
        select(DailyLog).where(
            and_(DailyLog.user_id == user.id, DailyLog.log_date == target_date)
        )
    )
    daily_log = result.scalar_one_or_none()

    if not daily_log:
        daily_log = DailyLog(user_id=user.id, log_date=target_date)
        db.add(daily_log)
        await db.flush()

    # Cargar lecturas y entradas de alimentos
    readings_result = await db.execute(
        select(GlucoseReading)
        .where(GlucoseReading.daily_log_id == daily_log.id)
        .order_by(GlucoseReading.reading_time)
    )
    readings = readings_result.scalars().all()

    foods_result = await db.execute(
        select(FoodEntry)
        .where(FoodEntry.daily_log_id == daily_log.id)
        .order_by(FoodEntry.eaten_at)
    )
    foods = foods_result.scalars().all()

    await db.commit()

    return {
        "id": daily_log.id,
        "date": daily_log.log_date.isoformat(),
        "avg_glucose": daily_log.avg_glucose,
        "total_carbs": daily_log.total_carbs,
        "total_insulin": daily_log.total_insulin_units,
        "mood": daily_log.mood_score,
        "energy": daily_log.energy_level,
        "had_constipation": daily_log.had_constipation,
        "readings": [
            {
                "id": r.id,
                "value": r.value_mg_dl,
                "type": r.reading_type.value,
                "meal_context": r.meal_context.value if r.meal_context else None,
                "time": r.reading_time.isoformat(),
                "is_reliable": r.is_reliable,
                "notes": r.notes,
            }
            for r in readings
        ],
        "foods": [
            {
                "id": f.id,
                "name": f.custom_food_name or (f.food.name if f.food else "—"),
                "carbs": f.carbs_g,
                "fiber": f.fiber_g,
                "meal_type": f.meal_type.value,
                "eaten_at": f.eaten_at.isoformat(),
                "insulin": f.insulin_units,
                "is_craving": f.is_craving,
                "cravings_notes": f.cravings_notes,
                "ml_label": f.ml_label,
            }
            for f in foods
        ],
    }


@router.patch("/daily-log/{log_id}")
async def update_daily_log(
    log_id: int,
    mood_score: Optional[int] = None,
    energy_level: Optional[int] = None,
    had_constipation: Optional[bool] = None,
    notes: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Actualiza campos del registro diario (mood, energía, digestión)."""
    log = await db.get(DailyLog, log_id)
    if not log or log.user_id != user.id:
        raise HTTPException(status_code=404, detail="Registro no encontrado")

    if mood_score is not None:
        log.mood_score = mood_score
    if energy_level is not None:
        log.energy_level = energy_level
    if had_constipation is not None:
        log.had_constipation = had_constipation
    if notes is not None:
        log.encrypted_notes = encrypt_health_data(notes)

    await db.commit()
    return {"message": "Registro actualizado"}


# ============================================================================
# LECTURAS DE GLUCOSA
# ============================================================================

@router.post("/glucose")
async def add_glucose_reading(
    data: GlucoseReadingRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Registra una lectura de glucosa.
    Vincula automáticamente al DailyLog del día correspondiente.
    """
    reading_time = data.reading_time or datetime.now(timezone.utc)
    target_date = reading_time.date()

    # Obtener o crear DailyLog
    result = await db.execute(
        select(DailyLog).where(
            and_(DailyLog.user_id == user.id, DailyLog.log_date == target_date)
        )
    )
    daily_log = result.scalar_one_or_none()
    if not daily_log:
        daily_log = DailyLog(user_id=user.id, log_date=target_date)
        db.add(daily_log)
        await db.flush()

    reading = GlucoseReading(
        daily_log_id=daily_log.id,
        value_mg_dl=data.value_mg_dl,
        reading_type=ReadingType(data.reading_type),
        meal_context=MealType(data.meal_context) if data.meal_context else None,
        linked_food_entry_id=data.linked_food_entry_id,
        reading_time=reading_time,
        notes=data.notes,
    )
    db.add(reading)

    # Recalcular promedios del día
    all_readings_result = await db.execute(
        select(GlucoseReading).where(GlucoseReading.daily_log_id == daily_log.id)
    )
    all_readings = all_readings_result.scalars().all()
    values = [r.value_mg_dl for r in all_readings] + [data.value_mg_dl]
    daily_log.avg_glucose = sum(values) / len(values)
    daily_log.min_glucose = min(values)
    daily_log.max_glucose = max(values)

    await db.commit()

    # Alerta si hipoglucemia severa (<54 mg/dL)
    alert = None
    if data.value_mg_dl < 54:
        alert = {
            "type": "hypoglycemia_severe",
            "message": "⚠️ Glucosa muy baja. Consume 15g de carbohidratos rápidos ahora.",
        }
    elif data.value_mg_dl < 70:
        alert = {
            "type": "hypoglycemia",
            "message": "Tu glucosa está baja. Considera un snack con carbohidratos.",
        }

    return {
        "reading_id": reading.id,
        "value": reading.value_mg_dl,
        "daily_avg": daily_log.avg_glucose,
        "alert": alert,
    }


# ============================================================================
# ENTRADAS DE ALIMENTOS + "MIS GUSTOS"
# ============================================================================

@router.post("/food")
async def add_food_entry(
    data: FoodEntryRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Registra un alimento consumido. Si es un antojo (is_craving=True),
    genera consejos de compensación empáticos sin juicios.
    """
    eaten_at = data.eaten_at or datetime.now(timezone.utc)
    target_date = eaten_at.date()

    # Obtener o crear DailyLog
    result = await db.execute(
        select(DailyLog).where(
            and_(DailyLog.user_id == user.id, DailyLog.log_date == target_date)
        )
    )
    daily_log = result.scalar_one_or_none()
    if not daily_log:
        daily_log = DailyLog(user_id=user.id, log_date=target_date)
        db.add(daily_log)
        await db.flush()

    # Si se seleccionó un alimento del catálogo, traer sus datos
    food_name = data.custom_food_name
    gi = data.glycemic_index
    if data.food_id:
        food = await db.get(Food, data.food_id)
        if food:
            food_name = food.name
            gi = gi or food.glycemic_index

    entry = FoodEntry(
        daily_log_id=daily_log.id,
        food_id=data.food_id,
        custom_food_name=data.custom_food_name,
        portion_size=data.portion_size,
        carbs_g=data.carbs_g * data.portion_size,
        fiber_g=(data.fiber_g or 0) * data.portion_size,
        fat_g=(data.fat_g or 0) * data.portion_size,
        protein_g=(data.protein_g or 0) * data.portion_size,
        glycemic_index=gi,
        insulin_units=data.insulin_units,
        meal_type=MealType(data.meal_type),
        eaten_at=eaten_at,
        cravings_notes=data.cravings_notes,
        is_craving=data.is_craving,
    )
    db.add(entry)

    # Recalcular totales del día
    all_foods_result = await db.execute(
        select(FoodEntry).where(FoodEntry.daily_log_id == daily_log.id)
    )
    all_foods = all_foods_result.scalars().all()
    daily_log.total_carbs = sum(f.carbs_g for f in all_foods) + entry.carbs_g
    daily_log.total_insulin_units = sum(
        f.insulin_units or 0 for f in all_foods
    ) + (entry.insulin_units or 0)

    await db.commit()

    # Generar consejos de compensación si es antojo
    compensation = None
    if data.is_craving and food_name:
        tips = generate_compensation_tips(food_name, entry.carbs_g, gi)
        compensation = {"food": tips.food_name, "tips": tips.tips}

    return {
        "entry_id": entry.id,
        "food_name": food_name,
        "total_carbs_today": daily_log.total_carbs,
        "compensation_tips": compensation,
    }


# ============================================================================
# CATÁLOGO DE ALIMENTOS (búsqueda)
# ============================================================================

@router.get("/foods/search")
async def search_foods(
    q: str = Query(..., min_length=2),
    limit: int = Query(20, le=50),
    db: AsyncSession = Depends(get_db),
):
    """Busca alimentos en el catálogo por nombre."""
    result = await db.execute(
        select(Food)
        .where(and_(Food.name.ilike(f"%{q}%"), Food.is_active == True))
        .limit(limit)
    )
    foods = result.scalars().all()
    return [
        {
            "id": f.id,
            "name": f.name,
            "category": f.category,
            "carbs": f.carbs_g,
            "fiber": f.fiber_g,
            "fat": f.fat_g,
            "protein": f.protein_g,
            "gi": f.glycemic_index,
            "image": f.image_url,
            "serving": f.serving_description,
        }
        for f in foods
    ]


# ============================================================================
# CONTACTOS DE EMERGENCIA
# ============================================================================

@router.post("/emergency-contacts")
async def add_emergency_contact(
    data: EmergencyContactRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Agrega un contacto de emergencia (Guardian)."""
    from app.models.user import EmergencyContact

    contact = EmergencyContact(
        user_id=user.id,
        name=data.name,
        phone=data.phone,
        relationship_type=data.relationship_type,
        priority=data.priority,
    )
    db.add(contact)
    await db.commit()
    return {"message": "Contacto de emergencia registrado", "id": contact.id}


@router.get("/emergency-contacts")
async def list_emergency_contacts(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Lista los contactos de emergencia del usuario."""
    from app.models.user import EmergencyContact

    result = await db.execute(
        select(EmergencyContact)
        .where(and_(EmergencyContact.user_id == user.id, EmergencyContact.is_active == True))
        .order_by(EmergencyContact.priority)
    )
    contacts = result.scalars().all()
    return [
        {
            "id": c.id,
            "name": c.name,
            "phone": c.phone,
            "relationship": c.relationship_type,
            "priority": c.priority,
        }
        for c in contacts
    ]


# ============================================================================
# ML & ANÁLISIS
# ============================================================================

@router.get("/analysis/trends")
async def get_food_trends(
    days: int = Query(30, ge=7, le=365),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Obtiene análisis de tendencias comida → glucosa."""
    trends = await analyze_food_glucose_trends(db, user.id, days)
    return [
        {
            "food": t.food_name,
            "avg_spike": round(t.avg_spike, 1),
            "max_spike": round(t.max_spike, 1),
            "spike_count": t.spike_count,
            "total_entries": t.total_entries,
            "label": t.label,
            "time_to_peak_min": round(t.avg_time_to_peak_minutes, 0),
        }
        for t in trends
    ]


@router.get("/analysis/hba1c")
async def get_hba1c_estimate(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Estimación proyectada de HbA1c."""
    estimate = await estimate_hba1c(db, user.id)
    if not estimate:
        return {"message": "Necesitas al menos 5 lecturas para la estimación"}
    return {
        "estimated_hba1c": estimate.estimated_value,
        "avg_glucose": estimate.avg_glucose,
        "weighted_avg": estimate.weighted_avg_glucose,
        "confidence": estimate.confidence,
        "data_points": estimate.data_points,
        "period_days": estimate.period_days,
        "interpretation": estimate.interpretation,
    }


@router.get("/analysis/digestive")
async def get_digestive_recommendation(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Recomendaciones digestivas automáticas."""
    rec = await check_digestive_adjustment(db, user.id)
    if not rec:
        return {"has_recommendation": False}
    return {
        "has_recommendation": True,
        "message": rec.message,
        "high_fiber_foods": rec.high_fiber_foods,
        "water_ml": rec.water_recommendation_ml,
    }


@router.post("/analysis/label-foods")
async def run_food_labeling(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Ejecuta el etiquetado automático de alimentos."""
    labels = await auto_label_foods(db, user.id)
    return labels


# ============================================================================
# EXPORTACIÓN MÉDICA
# ============================================================================

@router.get("/export/json")
async def export_medical_json(
    days: int = Query(30, ge=7, le=365),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Exporta datos en JSON estructurado para el médico."""
    report = await generate_medical_report_data(db, user.id, days)
    report["patient"] = {
        "name": user.full_name,
        "email": user.email,
        "id": user.id,
    }
    return report


@router.get("/history")
async def get_glucose_history(
    days: int = Query(7, ge=1, le=365),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Historial de lecturas de glucosa para gráficas."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    result = await db.execute(
        select(GlucoseReading)
        .join(DailyLog)
        .where(
            and_(
                DailyLog.user_id == user.id,
                GlucoseReading.reading_time >= cutoff,
            )
        )
        .order_by(GlucoseReading.reading_time)
    )
    readings = result.scalars().all()

    return [
        {
            "time": r.reading_time.isoformat(),
            "value": r.value_mg_dl,
            "type": r.reading_type.value,
        }
        for r in readings
    ]
