"""
============================================================================
GlucoWise - API de Pagos (Stripe, PayPal, Activation Keys)
============================================================================
DECISIÓN: Webhooks como fuente de verdad para el estado de suscripción.
NUNCA confiamos en el cliente para confirmar un pago.
============================================================================
"""

import json
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Header
from pydantic import BaseModel
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.config import get_settings
from app.api.auth import get_current_user
from app.models.user import User, MembershipStatus
from app.models.subscription import (
    Subscription, ActivationKey, Payment,
    PlanType, PaymentProvider,
)

router = APIRouter(prefix="/api/payments", tags=["payments"])
settings = get_settings()


# ============================================================================
# SCHEMAS
# ============================================================================

class ActivateKeyRequest(BaseModel):
    key: str


class CreateCheckoutRequest(BaseModel):
    plan: str  # "monthly" or "yearly"


# ============================================================================
# ACTIVACIÓN CON KEY (sin tarjeta)
# ============================================================================

@router.post("/activate-key")
async def activate_with_key(
    data: ActivateKeyRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Activa una suscripción usando un código alfanumérico.
    FLUJO: Validar key → Marcar como usada → Crear/actualizar suscripción
    """
    result = await db.execute(
        select(ActivationKey).where(
            and_(
                ActivationKey.key == data.key.strip().upper(),
                ActivationKey.is_used == False,
            )
        )
    )
    key = result.scalar_one_or_none()

    if not key:
        raise HTTPException(
            status_code=400,
            detail="Código inválido o ya utilizado",
        )

    # Marcar key como usada
    key.is_used = True
    key.used_by_user_id = user.id
    key.used_at = datetime.now(timezone.utc)

    # Crear o actualizar suscripción
    sub_result = await db.execute(
        select(Subscription).where(Subscription.user_id == user.id)
    )
    sub = sub_result.scalar_one_or_none()

    now = datetime.now(timezone.utc)
    expires = now + timedelta(days=key.duration_days)

    if sub:
        # Extender si ya tiene suscripción activa
        if sub.expires_at and sub.expires_at > now:
            expires = sub.expires_at + timedelta(days=key.duration_days)
        sub.plan = key.plan
        sub.provider = PaymentProvider.ACTIVATION_KEY
        sub.starts_at = now
        sub.expires_at = expires
        sub.is_active = True
    else:
        sub = Subscription(
            user_id=user.id,
            plan=key.plan,
            provider=PaymentProvider.ACTIVATION_KEY,
            starts_at=now,
            expires_at=expires,
            is_active=True,
        )
        db.add(sub)

    # Actualizar estado del usuario
    user.membership_status = MembershipStatus.ACTIVE

    # Registrar payment
    payment = Payment(
        user_id=user.id,
        provider=PaymentProvider.ACTIVATION_KEY,
        provider_payment_id=key.key,
        amount=0.0,
        currency="USD",
        status="succeeded",
        description=f"Activación con key: {key.key} ({key.duration_days} días)",
    )
    db.add(payment)

    await db.commit()

    return {
        "message": f"¡Cuenta activada por {key.duration_days} días!",
        "plan": key.plan.value,
        "expires_at": expires.isoformat(),
    }


# ============================================================================
# STRIPE
# ============================================================================

@router.post("/stripe/create-checkout")
async def create_stripe_checkout(
    data: CreateCheckoutRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Crea una sesión de Stripe Checkout.
    DECISIÓN: Checkout Sessions (hosted) en vez de Elements (embedded)
    porque reduce la carga de cumplimiento PCI-DSS al mínimo.
    """
    if not settings.STRIPE_SECRET_KEY:
        raise HTTPException(status_code=503, detail="Stripe no configurado")

    try:
        import stripe
        stripe.api_key = settings.STRIPE_SECRET_KEY

        price_id = (
            settings.STRIPE_PRICE_MONTHLY
            if data.plan == "monthly"
            else settings.STRIPE_PRICE_YEARLY
        )

        if not price_id:
            raise HTTPException(status_code=400, detail="Plan no disponible")

        session = stripe.checkout.Session.create(
            customer_email=user.email,
            payment_method_types=["card"],
            line_items=[{"price": price_id, "quantity": 1}],
            mode="subscription",
            success_url=f"{settings.ALLOWED_HOSTS}/dashboard?payment=success",
            cancel_url=f"{settings.ALLOWED_HOSTS}/pricing?payment=cancelled",
            metadata={"user_id": str(user.id)},
        )

        return {"checkout_url": session.url, "session_id": session.id}

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al crear sesión: {str(e)}")


@router.post("/stripe/webhook")
async def stripe_webhook(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """
    Webhook de Stripe para procesar eventos de pago.
    DECISIÓN: Verificamos la firma del webhook para prevenir
    ataques de replay/spoofing.
    """
    if not settings.STRIPE_SECRET_KEY or not settings.STRIPE_WEBHOOK_SECRET:
        raise HTTPException(status_code=503, detail="Stripe no configurado")

    import stripe
    stripe.api_key = settings.STRIPE_SECRET_KEY

    payload = await request.body()
    sig_header = request.headers.get("stripe-signature")

    try:
        event = stripe.Webhook.construct_event(
            payload, sig_header, settings.STRIPE_WEBHOOK_SECRET
        )
    except Exception:
        raise HTTPException(status_code=400, detail="Firma inválida")

    # Procesar eventos
    if event["type"] == "checkout.session.completed":
        session = event["data"]["object"]
        user_id = int(session["metadata"]["user_id"])

        user = await db.get(User, user_id)
        if user:
            user.membership_status = MembershipStatus.ACTIVE

            # Crear/actualizar suscripción
            sub_result = await db.execute(
                select(Subscription).where(Subscription.user_id == user_id)
            )
            sub = sub_result.scalar_one_or_none()
            now = datetime.now(timezone.utc)

            if not sub:
                sub = Subscription(user_id=user_id)
                db.add(sub)

            sub.plan = PlanType.MONTHLY
            sub.provider = PaymentProvider.STRIPE
            sub.stripe_customer_id = session.get("customer")
            sub.stripe_subscription_id = session.get("subscription")
            sub.starts_at = now
            sub.is_active = True

            # Registrar pago
            payment = Payment(
                user_id=user_id,
                provider=PaymentProvider.STRIPE,
                provider_payment_id=session["id"],
                amount=session["amount_total"] / 100,
                currency=session["currency"].upper(),
                status="succeeded",
            )
            db.add(payment)
            await db.commit()

    elif event["type"] == "customer.subscription.deleted":
        subscription_data = event["data"]["object"]
        sub_result = await db.execute(
            select(Subscription).where(
                Subscription.stripe_subscription_id == subscription_data["id"]
            )
        )
        sub = sub_result.scalar_one_or_none()
        if sub:
            sub.is_active = False
            sub.cancelled_at = datetime.now(timezone.utc)
            user = await db.get(User, sub.user_id)
            if user:
                user.membership_status = MembershipStatus.CANCELLED
            await db.commit()

    return {"received": True}


# ============================================================================
# API INTERNA: Días de trial para Landing Page
# ============================================================================

@router.get("/trial-info")
async def get_trial_info():
    """
    Endpoint público que retorna los días de trial actuales.
    La Landing Page lo consume para mostrar "Prueba gratis X días".
    """
    return {"trial_days": settings.TRIAL_DAYS}
