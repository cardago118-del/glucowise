"""
============================================================================
GlucoWise - Modelos de Suscripción y Pagos
============================================================================
DECISIÓN: Separamos Subscription (estado lógico) de Payment (transacciones)
porque un usuario puede tener múltiples pagos pero una sola suscripción
activa. ActivationKey es una tabla independiente para códigos sin tarjeta.
============================================================================
"""

from datetime import datetime, timezone
from sqlalchemy import (
    Column, Integer, String, Float, Boolean, DateTime, ForeignKey, Enum
)
from sqlalchemy.orm import relationship
import enum

from app.core.database import Base


class PlanType(str, enum.Enum):
    FREE = "free"
    MONTHLY = "monthly"
    YEARLY = "yearly"
    LIFETIME = "lifetime"


class PaymentProvider(str, enum.Enum):
    STRIPE = "stripe"
    PAYPAL = "paypal"
    ACTIVATION_KEY = "activation_key"


class Subscription(Base):
    """Estado actual de suscripción del usuario."""
    __tablename__ = "subscriptions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    
    plan = Column(Enum(PlanType), default=PlanType.FREE, nullable=False)
    provider = Column(Enum(PaymentProvider), nullable=True)
    
    # IDs externos de pasarelas
    stripe_customer_id = Column(String(100), nullable=True)
    stripe_subscription_id = Column(String(100), nullable=True)
    paypal_subscription_id = Column(String(100), nullable=True)
    
    # Fechas
    starts_at = Column(DateTime, nullable=True)
    expires_at = Column(DateTime, nullable=True)
    cancelled_at = Column(DateTime, nullable=True)
    
    is_active = Column(Boolean, default=True)
    
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    user = relationship("User", back_populates="subscription")

    def __repr__(self):
        return f"<Subscription User#{self.user_id} ({self.plan.value})>"


class ActivationKey(Base):
    """
    Códigos alfanuméricos para activar cuenta sin tarjeta.
    Formato: PRO-90-DAYS-A3F7B2C1
    """
    __tablename__ = "activation_keys"

    id = Column(Integer, primary_key=True, index=True)
    key = Column(String(50), unique=True, index=True, nullable=False)
    
    plan = Column(Enum(PlanType), nullable=False)
    duration_days = Column(Integer, nullable=False)
    
    # Estado
    is_used = Column(Boolean, default=False)
    used_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    used_at = Column(DateTime, nullable=True)
    
    # Admin tracking
    created_by = Column(String(100), nullable=True)
    batch_id = Column(String(50), nullable=True)  # Para rastrear lotes
    
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        status = "USED" if self.is_used else "AVAILABLE"
        return f"<ActivationKey {self.key} ({status})>"


class Payment(Base):
    """Registro de transacciones de pago."""
    __tablename__ = "payments"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    
    provider = Column(Enum(PaymentProvider), nullable=False)
    provider_payment_id = Column(String(200), nullable=True)
    
    amount = Column(Float, nullable=False)
    currency = Column(String(3), default="USD")
    status = Column(String(50), nullable=False)  # "succeeded", "failed", "refunded"
    
    description = Column(String(300), nullable=True)
    
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return f"<Payment ${self.amount} {self.status}>"
