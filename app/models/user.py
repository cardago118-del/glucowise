"""
============================================================================
GlucoWise - Modelo de Usuario
============================================================================
DECISIÓN DE MODELADO:
- Separamos User (autenticación) de HealthSurvey (perfil médico) porque:
  1. El perfil médico se actualiza cada 30 días (relación 1:N histórica)
  2. Datos de salud requieren encriptación AES-256 (columna separada)
  3. Principio de responsabilidad única: auth ≠ datos clínicos

- EmergencyContact es tabla separada porque un usuario puede tener
  múltiples contactos con diferentes prioridades.
============================================================================
"""

from datetime import datetime, timezone
from sqlalchemy import (
    Column, Integer, String, Boolean, DateTime, ForeignKey, Text, Enum
)
from sqlalchemy.orm import relationship
import enum

from app.core.database import Base


class MembershipStatus(str, enum.Enum):
    """
    Estados de membresía del usuario.
    DECISIÓN: Enum en DB para integridad referencial (no strings libres).
    """
    TRIAL = "trial"
    ACTIVE = "active"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class UserRole(str, enum.Enum):
    USER = "user"
    ADMIN = "admin"


class User(Base):
    """
    Modelo principal de usuario.
    
    DECISIÓN: No almacenamos datos médicos aquí. Este modelo es SOLO para
    autenticación y metadata de cuenta. Los datos de salud van encriptados
    en HealthSurvey y DailyLog.
    """
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    
    # --- Autenticación ---
    email = Column(String(255), unique=True, index=True, nullable=False)
    # DECISIÓN: Almacenamos el hash Argon2id, NUNCA el password en texto plano
    password_hash = Column(String(512), nullable=False)
    
    # --- Perfil Básico ---
    full_name = Column(String(200), nullable=False)
    phone = Column(String(20), nullable=True)
    date_of_birth = Column(DateTime, nullable=True)
    
    # --- Cuenta ---
    role = Column(Enum(UserRole), default=UserRole.USER, nullable=False)
    membership_status = Column(
        Enum(MembershipStatus), default=MembershipStatus.TRIAL, nullable=False
    )
    is_active = Column(Boolean, default=True)
    is_verified = Column(Boolean, default=False)
    
    # --- Timestamps ---
    # DECISIÓN: timezone.utc para consistencia global (no depender del server TZ)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )
    trial_ends_at = Column(DateTime, nullable=True)
    
    # --- Onboarding ---
    has_completed_survey = Column(Boolean, default=False)
    has_completed_tour = Column(Boolean, default=False)

    # --- Relaciones ---
    health_surveys = relationship("HealthSurvey", back_populates="user", lazy="selectin")
    daily_logs = relationship("DailyLog", back_populates="user", lazy="selectin")
    emergency_contacts = relationship("EmergencyContact", back_populates="user", lazy="selectin")
    subscription = relationship("Subscription", back_populates="user", uselist=False, lazy="selectin")

    def __repr__(self):
        return f"<User {self.email} ({self.membership_status.value})>"


class EmergencyContact(Base):
    """
    Contactos de emergencia ("Guardian") para alertas automáticas.
    
    DECISIÓN: Tabla separada permite múltiples contactos priorizados.
    El campo 'priority' determina a quién se alerta primero si la glucosa
    cae por debajo de 54 mg/dL (hipoglucemia severa según ADA).
    """
    __tablename__ = "emergency_contacts"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    
    name = Column(String(200), nullable=False)
    phone = Column(String(20), nullable=False)
    relationship_type = Column(String(50), nullable=True)  # "Esposo/a", "Padre/Madre", etc.
    priority = Column(Integer, default=1)  # 1 = primera llamada
    
    # DECISIÓN: El contacto puede desactivarse sin borrarse (soft-toggle)
    is_active = Column(Boolean, default=True)
    
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    # --- Relación ---
    user = relationship("User", back_populates="emergency_contacts")

    def __repr__(self):
        return f"<EmergencyContact {self.name} for User#{self.user_id}>"
