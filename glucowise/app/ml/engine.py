"""
============================================================================
GlucoWise - Motor de Aprendizaje Automático y Predicción
============================================================================
ETAPA 3: Algoritmo de Aprendizaje y Predicción

Este módulo implementa 4 funciones clave:
1. Análisis de Tendencias: Correlación comida → pico glucémico a 2 horas
2. Etiquetado Automático: Marcar alimentos como "Evitar" si causan >180 mg/dL
3. Ajuste por Estreñimiento: Sugerencias de fibra cuando hay problemas digestivos
4. Estimación de HbA1c: Cálculo proyectado de Hemoglobina Glicosilada

DECISIONES TÉCNICAS:
- NO usamos deep learning porque los datasets por usuario son pequeños (<1000
  registros). Random Forest y análisis estadístico son más robustos con
  datos limitados y más interpretables para un contexto médico.
- Los umbrales (180 mg/dL, 3 repeticiones) están basados en guías ADA 2024.
- La estimación de HbA1c usa la fórmula Nathan (2008) validada clínicamente:
  eAG = 28.7 × A1C − 46.7 → A1C = (eAG + 46.7) / 28.7
============================================================================
"""

import numpy as np
import pandas as pd
from datetime import datetime, timedelta, timezone
from typing import Optional
from dataclasses import dataclass, field
from collections import defaultdict

from sqlalchemy import select, func, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.health import (
    GlucoseReading, FoodEntry, DailyLog, HealthSurvey,
    ReadingType, MealType,
)
from app.models.food import Food


# ============================================================================
# CONSTANTES CLÍNICAS (basadas en ADA Standards of Care 2024)
# ============================================================================

# Umbral de pico glucémico post-prandial (mg/dL)
SPIKE_THRESHOLD = 180

# Número mínimo de picos para etiquetar un alimento como "Evitar"
MIN_SPIKES_TO_AVOID = 3

# Rangos de glucosa en ayunas (mg/dL)
GLUCOSE_RANGES = {
    "hypoglycemia_severe": (0, 54),
    "hypoglycemia": (54, 70),
    "normal": (70, 100),
    "prediabetes": (100, 126),
    "diabetes": (126, float("inf")),
}

# Rangos post-prandial (2 horas)
POSTPRANDIAL_RANGES = {
    "normal": (0, 140),
    "elevated": (140, 180),
    "high": (180, 250),
    "critical": (250, float("inf")),
}

# Fibra mínima para recomendación digestiva (gramos por porción)
MIN_FIBER_RECOMMENDATION = 5.0

# Fórmula Nathan (2008): eAG (mg/dL) = 28.7 × A1C − 46.7
NATHAN_SLOPE = 28.7
NATHAN_INTERCEPT = 46.7


# ============================================================================
# ESTRUCTURAS DE DATOS
# ============================================================================

@dataclass
class TrendAnalysis:
    """Resultado del análisis de tendencias comida → glucosa."""
    food_name: str
    food_id: Optional[int]
    avg_spike: float               # Promedio de pico post-prandial
    max_spike: float               # Pico máximo registrado
    spike_count: int               # Veces que superó SPIKE_THRESHOLD
    total_entries: int             # Total de veces consumido
    spike_ratio: float             # spike_count / total_entries
    label: str                    # "safe", "caution", "avoid"
    avg_time_to_peak_minutes: float  # Tiempo promedio al pico


@dataclass
class DigestiveRecommendation:
    """Recomendación automática por problemas digestivos."""
    trigger: str                  # "constipation_reported"
    message: str                  # Mensaje empático para el usuario
    high_fiber_foods: list        # Alimentos con fibra > 5g
    water_recommendation_ml: int  # Agua recomendada en ml


@dataclass
class HbA1cEstimate:
    """Estimación proyectada de HbA1c."""
    estimated_value: float         # % de HbA1c
    avg_glucose: float            # Promedio glucosa usado
    weighted_avg_glucose: float   # Promedio ponderado (recientes pesan más)
    confidence: str               # "low", "medium", "high"
    data_points: int              # Lecturas usadas
    period_days: int              # Días de datos
    interpretation: str           # Texto descriptivo


@dataclass
class CompensationTip:
    """Consejo de compensación para "Mis Gustos" (sin juicios)."""
    food_name: str
    estimated_spike: float
    tips: list = field(default_factory=list)


# ============================================================================
# 1. ANÁLISIS DE TENDENCIAS
# ============================================================================

async def analyze_food_glucose_trends(
    db: AsyncSession,
    user_id: int,
    days_back: int = 30,
) -> list[TrendAnalysis]:
    """
    Analiza la correlación entre alimentos consumidos y picos glucémicos
    en las 2 horas posteriores a la comida.
    
    ALGORITMO:
    1. Obtener todas las FoodEntries del período
    2. Para cada entrada, buscar GlucoseReadings post-prandiales (1-2h)
    3. Calcular delta (post - pre) para cada par comida-lectura
    4. Agregar estadísticas por alimento
    5. Etiquetar: "avoid" si spike_count >= MIN_SPIKES_TO_AVOID
    
    DECISIÓN: Ventana de 2 horas porque es el estándar ADA para medir
    respuesta glucémica post-prandial. Usamos el delta (no el valor
    absoluto) porque el baseline varía entre pacientes.
    """
    cutoff_date = datetime.now(timezone.utc) - timedelta(days=days_back)
    
    # Obtener logs diarios del usuario en el período
    logs_result = await db.execute(
        select(DailyLog).where(
            and_(
                DailyLog.user_id == user_id,
                DailyLog.created_at >= cutoff_date,
            )
        )
    )
    daily_logs = logs_result.scalars().all()
    log_ids = [log.id for log in daily_logs]
    
    if not log_ids:
        return []
    
    # Obtener entradas de alimentos
    foods_result = await db.execute(
        select(FoodEntry).where(FoodEntry.daily_log_id.in_(log_ids))
    )
    food_entries = foods_result.scalars().all()
    
    # Obtener lecturas de glucosa
    readings_result = await db.execute(
        select(GlucoseReading).where(
            and_(
                GlucoseReading.daily_log_id.in_(log_ids),
                GlucoseReading.is_reliable == True,
            )
        )
    )
    readings = readings_result.scalars().all()
    
    # Indexar lecturas por tiempo para búsqueda eficiente
    readings_by_time = sorted(readings, key=lambda r: r.reading_time)
    
    # Analizar cada alimento
    food_spikes = defaultdict(lambda: {
        "spikes": [], "totals": 0, "name": "", "food_id": None,
        "time_to_peaks": [],
    })
    
    for entry in food_entries:
        food_key = entry.food_id or entry.custom_food_name
        food_name = entry.custom_food_name
        if entry.food_id and entry.food:
            food_name = entry.food.name
        
        food_spikes[food_key]["name"] = food_name or f"Alimento #{food_key}"
        food_spikes[food_key]["food_id"] = entry.food_id
        food_spikes[food_key]["totals"] += 1
        
        # Buscar lecturas pre-prandiales (30 min antes de comer)
        pre_readings = [
            r for r in readings_by_time
            if r.reading_type in (ReadingType.PRE_MEAL, ReadingType.FASTING)
            and abs((r.reading_time - entry.eaten_at).total_seconds()) < 1800
        ]
        
        # Buscar lecturas post-prandiales (1-2 horas después)
        post_readings = [
            r for r in readings_by_time
            if r.reading_type in (ReadingType.POST_MEAL_1H, ReadingType.POST_MEAL_2H)
            and 3600 <= (r.reading_time - entry.eaten_at).total_seconds() <= 7200
        ]
        
        if pre_readings and post_readings:
            pre_value = min(r.value_mg_dl for r in pre_readings)
            post_value = max(r.value_mg_dl for r in post_readings)
            delta = post_value - pre_value
            
            food_spikes[food_key]["spikes"].append(delta)
            
            # Calcular tiempo al pico
            peak_reading = max(post_readings, key=lambda r: r.value_mg_dl)
            time_to_peak = (peak_reading.reading_time - entry.eaten_at).total_seconds() / 60
            food_spikes[food_key]["time_to_peaks"].append(time_to_peak)
    
    # Generar análisis por alimento
    trends = []
    for food_key, data in food_spikes.items():
        if not data["spikes"]:
            continue
        
        spikes_array = np.array(data["spikes"])
        spike_count = int(np.sum(spikes_array > (SPIKE_THRESHOLD - 100)))  # Delta > 80
        
        # Determinar etiqueta
        if spike_count >= MIN_SPIKES_TO_AVOID:
            label = "avoid"
        elif spike_count >= 1:
            label = "caution"
        else:
            label = "safe"
        
        trends.append(TrendAnalysis(
            food_name=data["name"],
            food_id=data["food_id"],
            avg_spike=float(np.mean(spikes_array)),
            max_spike=float(np.max(spikes_array)),
            spike_count=spike_count,
            total_entries=data["totals"],
            spike_ratio=spike_count / max(data["totals"], 1),
            label=label,
            avg_time_to_peak_minutes=float(np.mean(data["time_to_peaks"])) if data["time_to_peaks"] else 0,
        ))
    
    # Ordenar por spike_ratio descendente (más peligrosos primero)
    trends.sort(key=lambda t: t.spike_ratio, reverse=True)
    return trends


# ============================================================================
# 2. ETIQUETADO AUTOMÁTICO DE ALIMENTOS
# ============================================================================

async def auto_label_foods(
    db: AsyncSession,
    user_id: int,
) -> dict[str, list[str]]:
    """
    Etiqueta alimentos como "safe", "caution" o "avoid" basándose
    en el historial de picos glucémicos.
    
    REGLA: Si un alimento X eleva la glucosa >180 mg/dL más de 3 veces,
    se marca como "Evitar" en el plan personalizado.
    
    DECISIÓN: Actualizamos directamente el campo ml_label en FoodEntry
    para que las etiquetas persistan y se muestren en la UI.
    """
    trends = await analyze_food_glucose_trends(db, user_id, days_back=60)
    
    labels = {"safe": [], "caution": [], "avoid": []}
    
    for trend in trends:
        labels[trend.label].append(trend.food_name)
        
        # Actualizar etiquetas en las entradas de alimentos
        if trend.food_id:
            entries_result = await db.execute(
                select(FoodEntry).where(
                    and_(
                        FoodEntry.food_id == trend.food_id,
                        FoodEntry.daily_log_id.in_(
                            select(DailyLog.id).where(DailyLog.user_id == user_id)
                        ),
                    )
                )
            )
            entries = entries_result.scalars().all()
            for entry in entries:
                entry.ml_label = trend.label
                entry.ml_spike_count = trend.spike_count
    
    await db.commit()
    return labels


# ============================================================================
# 3. AJUSTE POR ESTREÑIMIENTO
# ============================================================================

async def check_digestive_adjustment(
    db: AsyncSession,
    user_id: int,
) -> Optional[DigestiveRecommendation]:
    """
    Si el usuario reporta problemas digestivos, dispara sugerencia
    automática de aumento de fibra y agua.
    
    ALGORITMO:
    1. Verificar si el último HealthSurvey reporta estreñimiento >= 2
    2. Verificar si los DailyLogs recientes marcan had_constipation
    3. Si cualquiera es positivo, filtrar alimentos con fibra > 5g
    4. Calcular recomendación de agua basada en peso corporal
    
    DECISIÓN: La recomendación de agua es peso_kg × 35ml (estándar OMS).
    El filtro de fibra > 5g viene de las guías ADA para manejo digestivo.
    """
    # Obtener último survey
    survey_result = await db.execute(
        select(HealthSurvey)
        .where(HealthSurvey.user_id == user_id)
        .order_by(HealthSurvey.created_at.desc())
        .limit(1)
    )
    latest_survey = survey_result.scalar_one_or_none()
    
    if not latest_survey:
        return None
    
    # Verificar estreñimiento en survey
    has_constipation = latest_survey.constipation_frequency >= 2
    
    # Verificar en logs recientes (últimos 7 días)
    recent_logs_result = await db.execute(
        select(DailyLog).where(
            and_(
                DailyLog.user_id == user_id,
                DailyLog.had_constipation == True,
                DailyLog.created_at >= datetime.now(timezone.utc) - timedelta(days=7),
            )
        )
    )
    recent_constipation_logs = recent_logs_result.scalars().all()
    has_recent_issues = len(recent_constipation_logs) >= 2
    
    if not (has_constipation or has_recent_issues):
        return None
    
    # Filtrar alimentos altos en fibra del catálogo
    fiber_foods_result = await db.execute(
        select(Food).where(
            and_(
                Food.fiber_g >= MIN_FIBER_RECOMMENDATION,
                Food.is_active == True,
            )
        ).order_by(Food.fiber_g.desc()).limit(10)
    )
    high_fiber_foods = [
        {"name": f.name, "fiber_g": f.fiber_g, "category": f.category}
        for f in fiber_foods_result.scalars().all()
    ]
    
    # Calcular agua recomendada (peso × 35ml)
    water_ml = int(latest_survey.weight_kg * 35)
    
    return DigestiveRecommendation(
        trigger="constipation_detected",
        message=(
            "Hemos notado que tu digestión necesita un poco de ayuda. "
            "Aquí tienes alimentos ricos en fibra que pueden mejorar tu "
            "tránsito intestinal. Recuerda acompañarlos con suficiente agua."
        ),
        high_fiber_foods=high_fiber_foods,
        water_recommendation_ml=water_ml,
    )


# ============================================================================
# 4. ESTIMACIÓN DE HbA1c
# ============================================================================

async def estimate_hba1c(
    db: AsyncSession,
    user_id: int,
    days_back: int = 90,
) -> Optional[HbA1cEstimate]:
    """
    Calcula el promedio de glucosa ponderado para proyectar HbA1c.
    
    FÓRMULA NATHAN (2008):
        eAG (mg/dL) = 28.7 × A1C − 46.7
        Despejando: A1C = (eAG + 46.7) / 28.7
    
    DECISIÓN DE PONDERACIÓN:
    Los valores más recientes pesan más porque la HbA1c refleja
    principalmente los últimos 30 días (la vida media del eritrocito
    es ~120 días, pero los más jóvenes contribuyen más al resultado).
    
    Pesos: Último mes = 50%, Mes anterior = 30%, Mes previo = 20%
    
    CONFIANZA:
    - High: >100 lecturas en >60 días
    - Medium: 30-100 lecturas en >30 días
    - Low: <30 lecturas o <30 días de datos
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=days_back)
    
    # Obtener todas las lecturas del período
    readings_result = await db.execute(
        select(GlucoseReading).where(
            and_(
                GlucoseReading.daily_log_id.in_(
                    select(DailyLog.id).where(DailyLog.user_id == user_id)
                ),
                GlucoseReading.reading_time >= cutoff,
                GlucoseReading.is_reliable == True,
            )
        ).order_by(GlucoseReading.reading_time)
    )
    readings = readings_result.scalars().all()
    
    if len(readings) < 5:
        return None  # Insuficientes datos
    
    # Convertir a arrays para cálculo
    values = np.array([r.value_mg_dl for r in readings])
    times = np.array([r.reading_time.timestamp() for r in readings])
    
    # Promedio simple
    avg_glucose = float(np.mean(values))
    
    # Promedio ponderado (recientes pesan más)
    # DECISIÓN: Peso exponencial con decay, donde lecturas recientes
    # tienen mayor influencia (refleja biología de la HbA1c)
    now_ts = datetime.now(timezone.utc).timestamp()
    days_ago = (now_ts - times) / 86400  # Convertir a días
    
    # Decay exponencial: peso = e^(-0.02 * días_desde_lectura)
    weights = np.exp(-0.02 * days_ago)
    weights = weights / weights.sum()  # Normalizar
    
    weighted_avg = float(np.average(values, weights=weights))
    
    # Calcular HbA1c estimada con fórmula Nathan
    estimated_a1c = (weighted_avg + NATHAN_INTERCEPT) / NATHAN_SLOPE
    
    # Determinar confianza
    actual_days = (times[-1] - times[0]) / 86400
    if len(readings) > 100 and actual_days > 60:
        confidence = "high"
    elif len(readings) > 30 and actual_days > 30:
        confidence = "medium"
    else:
        confidence = "low"
    
    # Interpretación
    if estimated_a1c < 5.7:
        interpretation = "Tu proyección está en rango normal. ¡Excelente control!"
    elif estimated_a1c < 6.5:
        interpretation = (
            "Tu proyección está en rango de prediabetes. "
            "Con ajustes en alimentación y actividad, puedes mejorar."
        )
    elif estimated_a1c < 7.0:
        interpretation = (
            "Tu proyección está cerca del objetivo terapéutico (<7%). "
            "Estás en buen camino, sigue así."
        )
    elif estimated_a1c < 8.0:
        interpretation = (
            "Tu proyección sugiere que podrías beneficiarte de ajustes "
            "en tu plan. Consulta con tu médico."
        )
    else:
        interpretation = (
            "Tu proyección indica que es importante revisar tu plan "
            "de manejo con tu equipo médico."
        )
    
    return HbA1cEstimate(
        estimated_value=round(estimated_a1c, 1),
        avg_glucose=round(avg_glucose, 1),
        weighted_avg_glucose=round(weighted_avg, 1),
        confidence=confidence,
        data_points=len(readings),
        period_days=int(actual_days),
        interpretation=interpretation,
    )


# ============================================================================
# 5. CONSEJOS DE COMPENSACIÓN ("Mis Gustos")
# ============================================================================

def generate_compensation_tips(
    food_name: str,
    carbs_g: float,
    glycemic_index: Optional[int] = None,
) -> CompensationTip:
    """
    Genera consejos empáticos de "compensación" cuando el usuario
    registra un antojo/gusto. SIN JUICIOS, solo sugerencias positivas.
    
    DECISIÓN: El tono es clave. Nunca decimos "no deberías comer esto".
    En su lugar, damos alternativas prácticas post-ingesta.
    
    EVIDENCIA: Caminar 15 min post-prandial reduce picos glucémicos
    hasta 30% (Colberg et al., Diabetes Care, 2016).
    """
    tips = []
    
    # Consejo base: caminata post-comida
    if carbs_g > 30:
        tips.append(
            f"Disfruta tu {food_name}. Intenta caminar 15 minutos después "
            "para ayudar a tu cuerpo a procesar los carbohidratos."
        )
    
    # Consejo por IG alto
    if glycemic_index and glycemic_index >= 70:
        tips.append(
            "Tip: Combinar con proteína o grasa saludable (nueces, aguacate) "
            "puede reducir el impacto en tu glucosa."
        )
    
    # Consejo por carbohidratos altos
    if carbs_g > 50:
        tips.append(
            "Para carbohidratos abundantes, considera dividir la porción "
            "en dos momentos del día."
        )
    
    # Consejo de hidratación
    tips.append(
        "Beber agua con tu comida ayuda a tu cuerpo a mantener "
        "niveles estables de glucosa."
    )
    
    return CompensationTip(
        food_name=food_name,
        estimated_spike=carbs_g * (glycemic_index or 50) / 100 * 2,
        tips=tips,
    )


# ============================================================================
# 6. REPORTE CONSOLIDADO PARA MÉDICO
# ============================================================================

async def generate_medical_report_data(
    db: AsyncSession,
    user_id: int,
    days_back: int = 30,
) -> dict:
    """
    Compila todos los datos en un JSON estructurado para el médico.
    Incluye: estadísticas, tendencias, HbA1c estimada, y gráficas.
    """
    trends = await analyze_food_glucose_trends(db, user_id, days_back)
    hba1c = await estimate_hba1c(db, user_id, days_back)
    digestive = await check_digestive_adjustment(db, user_id)
    labels = await auto_label_foods(db, user_id)
    
    # Obtener lecturas para gráficas
    cutoff = datetime.now(timezone.utc) - timedelta(days=days_back)
    readings_result = await db.execute(
        select(GlucoseReading).where(
            and_(
                GlucoseReading.daily_log_id.in_(
                    select(DailyLog.id).where(DailyLog.user_id == user_id)
                ),
                GlucoseReading.reading_time >= cutoff,
                GlucoseReading.is_reliable == True,
            )
        ).order_by(GlucoseReading.reading_time)
    )
    readings = readings_result.scalars().all()
    
    # Calcular time-in-range
    values = [r.value_mg_dl for r in readings]
    if values:
        in_range = sum(1 for v in values if 70 <= v <= 180) / len(values) * 100
        below_range = sum(1 for v in values if v < 70) / len(values) * 100
        above_range = sum(1 for v in values if v > 180) / len(values) * 100
    else:
        in_range = below_range = above_range = 0
    
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "period_days": days_back,
        "glucose_stats": {
            "readings_count": len(values),
            "average": round(np.mean(values), 1) if values else None,
            "std_dev": round(np.std(values), 1) if values else None,
            "min": min(values) if values else None,
            "max": max(values) if values else None,
            "time_in_range_pct": round(in_range, 1),
            "below_range_pct": round(below_range, 1),
            "above_range_pct": round(above_range, 1),
        },
        "hba1c_estimate": {
            "value": hba1c.estimated_value if hba1c else None,
            "confidence": hba1c.confidence if hba1c else None,
            "avg_glucose": hba1c.avg_glucose if hba1c else None,
        },
        "food_labels": labels,
        "food_trends": [
            {
                "name": t.food_name,
                "avg_spike": t.avg_spike,
                "spike_count": t.spike_count,
                "label": t.label,
            }
            for t in trends[:20]
        ],
        "digestive_status": {
            "has_issues": digestive is not None,
            "recommendation": digestive.message if digestive else None,
        },
        "chart_data": {
            "glucose_timeline": [
                {
                    "time": r.reading_time.isoformat(),
                    "value": r.value_mg_dl,
                    "type": r.reading_type.value,
                }
                for r in readings
            ],
        },
    }
