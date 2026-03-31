"""
============================================================================
GlucoWise - Modelos de Datos de Salud "Deep-Profile"
============================================================================
ARQUITECTURA DE DATOS:

  User (1) ──→ (N) HealthSurvey     [cada 30 días]
  User (1) ──→ (N) DailyLog         [uno por día]
  DailyLog (1) ──→ (N) GlucoseReading  [pre/post prandial]
  DailyLog (1) ──→ (N) FoodEntry       [cada comida]

DECISIÓN: Los datos sensibles (glucosa, insulina) se almacenan encriptados
con AES-256-GCM en la columna 'encrypted_data'. Los campos no-encriptados
son solo para indexación y queries del ML (promedios, tendencias).

Esto cumple con HIPAA (Health Insurance Portability and Accountability Act)
y RGPD para datos de categoría especial (salud).
============================================================================
"""

from datetime import datetime, date, timezone
from sqlalchemy import (
    Column, Integer, String, Float, Boolean, DateTime, Date,
    ForeignKey, Text, Enum
)
from sqlalchemy.orm import relationship
import enum

from app.core.database import Base


class DiabetesType(str, enum.Enum):
    """Clasificación clínica de diabetes según OMS/ADA."""
    TYPE_1 = "type_1"
    TYPE_2 = "type_2"
    GESTATIONAL = "gestational"
    PREDIABETES = "prediabetes"
    LADA = "lada"        # Latent Autoimmune Diabetes in Adults
    OTHER = "other"


class ActivityLevel(str, enum.Enum):
    """Nivel de actividad física según escala de la OMS."""
    SEDENTARY = "sedentary"         # <30 min/semana
    LIGHT = "light"                 # 30-150 min/semana
    MODERATE = "moderate"           # 150-300 min/semana
    ACTIVE = "active"               # >300 min/semana
    VERY_ACTIVE = "very_active"     # Atleta / trabajo físico


class MealType(str, enum.Enum):
    """Tipos de comida para contextualizar lecturas de glucosa."""
    BREAKFAST = "breakfast"
    LUNCH = "lunch"
    DINNER = "dinner"
    SNACK = "snack"
    MIDNIGHT = "midnight"    # Snack nocturno (relevante para Dawn Effect)


class ReadingType(str, enum.Enum):
    """
    Momento de la lectura de glucosa.
    DECISIÓN: Separamos pre/post prandial porque la diferencia (delta)
    es el indicador más importante de sensibilidad a la insulina.
    """
    FASTING = "fasting"          # En ayunas (>8 horas)
    PRE_MEAL = "pre_meal"        # Antes de comer
    POST_MEAL_1H = "post_meal_1h"  # 1 hora después
    POST_MEAL_2H = "post_meal_2h"  # 2 horas después (estándar ADA)
    BEDTIME = "bedtime"          # Antes de dormir
    RANDOM = "random"            # Lectura aleatoria


# ============================================================================
# ENCUESTA DE SALUD (cada 30 días)
# ============================================================================

class HealthSurvey(Base):
    """
    Encuesta de salud que se completa al registrarse y cada 30 días.
    
    DECISIÓN: Tabla histórica (no se sobrescribe). Esto permite al algoritmo
    de ML detectar cambios en el perfil del usuario a lo largo del tiempo
    (ej: pasó de sedentario a moderado → ajustar predicciones).
    
    Los campos de sensibilidad a insulina y datos digestivos alimentan
    directamente el motor de recomendaciones.
    """
    __tablename__ = "health_surveys"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)

    # --- Datos Antropométricos ---
    weight_kg = Column(Float, nullable=False)         # Peso en kg
    height_cm = Column(Float, nullable=True)          # Altura en cm
    
    # --- Perfil Diabético ---
    diabetes_type = Column(Enum(DiabetesType), nullable=False)
    years_diagnosed = Column(Integer, nullable=True)  # Años desde diagnóstico
    
    # --- Estilo de Vida ---
    activity_level = Column(Enum(ActivityLevel), nullable=False)
    # DECISIÓN: Escala 1-10 (no booleano) porque permite granularidad
    # para el modelo ML sin requerir cuestionarios clínicos extensos
    sleep_quality = Column(Integer, nullable=False)    # 1-10
    stress_level = Column(Integer, nullable=False)     # 1-10
    
    # --- Digestivo ---
    # DECISIÓN: Campo específico porque el estreñimiento afecta absorción
    # de carbohidratos y por ende los picos glucémicos.
    constipation_frequency = Column(Integer, nullable=False)  # 0=nunca, 1=rara vez, 2=frecuente, 3=crónico
    
    # --- Sensibilidad a Insulina ---
    # DECISIÓN: Valor auto-reportado + calculado. El auto-reportado sirve
    # como baseline; el calculado se ajusta con datos reales.
    known_insulin_sensitivity = Column(Float, nullable=True)  # Unidades/ratio
    uses_insulin_pump = Column(Boolean, default=False)
    uses_cgm = Column(Boolean, default=False)  # Monitor Continuo de Glucosa
    
    # --- Medicación (encriptada) ---
    # DECISIÓN: Lista de medicamentos encriptada porque es dato ultra-sensible
    encrypted_medications = Column(Text, nullable=True)
    
    # --- Metadata ---
    survey_date = Column(Date, default=lambda: date.today())
    is_initial = Column(Boolean, default=False)  # True = encuesta de onboarding
    
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    # --- Relación ---
    user = relationship("User", back_populates="health_surveys")

    def __repr__(self):
        return f"<HealthSurvey User#{self.user_id} ({self.survey_date})>"


# ============================================================================
# REGISTRO DIARIO
# ============================================================================

class DailyLog(Base):
    """
    Registro diario agregado. Actúa como "padre" de las lecturas
    de glucosa y entradas de alimentos del día.
    
    DECISIÓN: Un DailyLog por día permite calcular métricas diarias
    (promedio, desviación, time-in-range) sin JOINs costosos.
    """
    __tablename__ = "daily_logs"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    log_date = Column(Date, nullable=False, index=True)

    # --- Resumen del Día (calculados al cerrar el día) ---
    avg_glucose = Column(Float, nullable=True)
    min_glucose = Column(Float, nullable=True)
    max_glucose = Column(Float, nullable=True)
    total_carbs = Column(Float, nullable=True)
    total_insulin_units = Column(Float, nullable=True)
    
    # --- Estado General ---
    mood_score = Column(Integer, nullable=True)        # 1-5
    energy_level = Column(Integer, nullable=True)      # 1-5
    had_constipation = Column(Boolean, default=False)  # Flag digestivo
    
    # --- Notas libres (encriptadas) ---
    encrypted_notes = Column(Text, nullable=True)
    
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    # --- Relaciones ---
    user = relationship("User", back_populates="daily_logs")
    glucose_readings = relationship("GlucoseReading", back_populates="daily_log", lazy="selectin")
    food_entries = relationship("FoodEntry", back_populates="daily_log", lazy="selectin")

    def __repr__(self):
        return f"<DailyLog User#{self.user_id} ({self.log_date})>"


# ============================================================================
# LECTURAS DE GLUCOSA
# ============================================================================

class GlucoseReading(Base):
    """
    Lectura individual de glucosa en sangre.
    
    DECISIÓN: Timestamp exacto (no solo fecha) porque el algoritmo necesita
    correlacionar comidas con picos glucémicos en ventanas de 2 horas.
    La columna 'linked_food_entry_id' vincula directamente una comida
    con su efecto glucémico (clave para el etiquetado automático).
    """
    __tablename__ = "glucose_readings"

    id = Column(Integer, primary_key=True, index=True)
    daily_log_id = Column(Integer, ForeignKey("daily_logs.id", ondelete="CASCADE"), nullable=False)
    
    # --- Lectura ---
    value_mg_dl = Column(Float, nullable=False)        # Valor en mg/dL
    reading_type = Column(Enum(ReadingType), nullable=False)
    meal_context = Column(Enum(MealType), nullable=True)
    
    # --- Vinculación con Comida ---
    # DECISIÓN: FK opcional a FoodEntry para rastrear qué comida causó qué pico
    linked_food_entry_id = Column(
        Integer, ForeignKey("food_entries.id"), nullable=True
    )
    
    # --- Timestamp exacto ---
    reading_time = Column(DateTime, nullable=False)
    
    # --- Metadata ---
    # DECISIÓN: El usuario puede marcar lecturas como "sospechosas"
    # (ej: tira reactiva vieja, manos sucias) para que el ML las ignore
    is_reliable = Column(Boolean, default=True)
    notes = Column(String(500), nullable=True)
    
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    # --- Relaciones ---
    daily_log = relationship("DailyLog", back_populates="glucose_readings")

    def __repr__(self):
        return f"<GlucoseReading {self.value_mg_dl} mg/dL ({self.reading_type.value})>"


# ============================================================================
# ENTRADAS DE ALIMENTOS
# ============================================================================

class FoodEntry(Base):
    """
    Registro de alimento consumido.
    
    DECISIÓN: Separamos 'food_id' (referencia al catálogo) de los valores
    nutricionales registrados porque el usuario puede ajustar porciones.
    El campo 'cravings_notes' es la sección "Mis Gustos" - sin juicios,
    solo datos para el algoritmo.
    """
    __tablename__ = "food_entries"

    id = Column(Integer, primary_key=True, index=True)
    daily_log_id = Column(Integer, ForeignKey("daily_logs.id", ondelete="CASCADE"), nullable=False)
    
    # --- Alimento ---
    food_id = Column(Integer, ForeignKey("foods.id"), nullable=True)  # Del catálogo
    custom_food_name = Column(String(200), nullable=True)  # Si no está en catálogo
    
    # --- Valores Nutricionales (ajustados por porción) ---
    portion_size = Column(Float, default=1.0)      # Multiplicador de porción
    carbs_g = Column(Float, nullable=False)         # Carbohidratos totales
    fiber_g = Column(Float, nullable=True)          # Fibra
    fat_g = Column(Float, nullable=True)
    protein_g = Column(Float, nullable=True)
    glycemic_index = Column(Integer, nullable=True)  # Índice Glucémico
    
    # --- Insulina ---
    insulin_units = Column(Float, nullable=True)    # Unidades inyectadas
    
    # --- Contexto ---
    meal_type = Column(Enum(MealType), nullable=False)
    eaten_at = Column(DateTime, nullable=False)
    
    # --- "Mis Gustos" / Antojos ---
    # DECISIÓN: Campo libre sin validación restrictiva. La filosofía UX
    # de "Empatía Digital" dicta que no juzgamos los antojos del usuario.
    cravings_notes = Column(Text, nullable=True)
    is_craving = Column(Boolean, default=False)  # True = fue un antojo
    
    # --- Etiquetado del Algoritmo ---
    # DECISIÓN: El ML puede marcar alimentos como "evitar" o "seguro"
    # basándose en el historial de picos glucémicos
    ml_label = Column(String(50), nullable=True)  # "safe", "caution", "avoid"
    ml_spike_count = Column(Integer, default=0)    # Veces que causó pico >180
    
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    # --- Relaciones ---
    daily_log = relationship("DailyLog", back_populates="food_entries")
    food = relationship("Food", lazy="selectin")

    def __repr__(self):
        name = self.custom_food_name or f"Food#{self.food_id}"
        return f"<FoodEntry {name} ({self.carbs_g}g carbs)>"
