"""
============================================================================
GlucoWise - API de Pagos (Stripe + PayPal)
============================================================================
PayPal: suscripción recurrente con Plan creado on-the-fly si no existe.
Stripe: Checkout Session con el Price ID configurado.
Webhooks como fuente de verdad para el estado de suscripción.
============================================================================
"""

import httpx
import json
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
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
    plan: str   # "monthly" | "yearly"


# ============================================================================
# HELPERS PAYPAL
# ============================================================================

async def _paypal_access_token() -> str:
    """Obtiene token de acceso OAuth2 de PayPal."""
    base = "https://api-m.paypal.com" if settings.PAYPAL_MODE == "live" else "https://api-m.sandbox.paypal.com"
    async with httpx.AsyncClient() as client:
        r = await client.post(
            f"{base}/v1/oauth2/token",
            data={"grant_type": "client_credentials"},
            auth=(settings.PAYPAL_CLIENT_ID, settings.PAYPAL_CLIENT_SECRET),
            headers={"Accept": "application/json"},
        )
        r.raise_for_status()
        return r.json()["access_token"]


async def _paypal_get_or_create_plan(token: str, plan_type: str) -> str:
    """
    Busca planes activos en PayPal. Si no hay ninguno lo crea.
    De esta forma el Plan ID nunca queda hardcodeado.
    """
    base = "https://api-m.paypal.com" if settings.PAYPAL_MODE == "live" else "https://api-m.sandbox.paypal.com"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    # Buscar planes existentes
    async with httpx.AsyncClient() as client:
        r = await client.get(f"{base}/v1/billing/plans?status=ACTIVE&page_size=20", headers=headers)
        if r.status_code == 200:
            plans = r.json().get("plans", [])
            for p in plans:
                if plan_type.lower() in p.get("name", "").lower():
                    return p["id"]

    # Crear producto si no existe
    async with httpx.AsyncClient() as client:
        prod_r = await client.post(f"{base}/v1/catalogs/products", headers=headers, json={
            "name": "GlucoWise Premium",
            "type": "SERVICE",
            "category": "SOFTWARE",
        })
        product_id = prod_r.json()["id"]

    # Definir ciclo de facturación según plan
    if plan_type == "yearly":
        interval, amount, name = "YEAR", "99.00", "GlucoWise Anual"
    else:
        interval, amount, name = "MONTH", "9.99", "GlucoWise Mensual"

    plan_body = {
        "product_id": product_id,
        "name": name,
        "status": "ACTIVE",
        "billing_cycles": [{
            "frequency": {"interval_unit": interval, "interval_count": 1},
            "tenure_type": "REGULAR",
            "sequence": 1,
            "total_cycles": 0,
            "pricing_scheme": {"fixed_price": {"value": amount, "currency_code": "USD"}},
        }],
        "payment_preferences": {"auto_bill_outstanding": True, "payment_failure_threshold": 3},
    }

    async with httpx.AsyncClient() as client:
        r = await client.post(f"{base}/v1/billing/plans", headers=headers, json=plan_body)
        r.raise_for_status()
        plan_id = r.json()["id"]
        print(f"[PAYPAL] Plan creado: {plan_id}")
        return plan_id


# ============================================================================
# ACTIVACIÓN CON KEY
# ============================================================================

@router.post("/activate-key")
async def activate_with_key(
    data: ActivateKeyRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(ActivationKey).where(
            and_(ActivationKey.key == data.key.strip().upper(), ActivationKey.is_used == False)
        )
    )
    key = result.scalar_one_or_none()
    if not key:
        raise HTTPException(status_code=400, detail="Código inválido o ya utilizado")

    key.is_used = True
    key.used_by_user_id = user.id
    key.used_at = datetime.now(timezone.utc)

    sub_result = await db.execute(select(Subscription).where(Subscription.user_id == user.id))
    sub = sub_result.scalar_one_or_none()
    now = datetime.now(timezone.utc)
    expires = now + timedelta(days=key.duration_days)

    if sub:
        if sub.expires_at and sub.expires_at > now:
            expires = sub.expires_at + timedelta(days=key.duration_days)
        sub.plan = key.plan
        sub.provider = PaymentProvider.ACTIVATION_KEY
        sub.starts_at = now
        sub.expires_at = expires
        sub.is_active = True
    else:
        sub = Subscription(
            user_id=user.id, plan=key.plan, provider=PaymentProvider.ACTIVATION_KEY,
            starts_at=now, expires_at=expires, is_active=True,
        )
        db.add(sub)

    user.membership_status = MembershipStatus.ACTIVE
    payment = Payment(
        user_id=user.id, provider=PaymentProvider.ACTIVATION_KEY,
        provider_payment_id=key.key, amount=0.0, currency="USD",
        status="succeeded", description=f"Key: {key.key} ({key.duration_days} días)",
    )
    db.add(payment)
    await db.commit()

    # Correo de confirmación
    try:
        from app.services.email import send_subscription_confirmed
        send_subscription_confirmed(
            to_email=user.email, full_name=user.full_name,
            plan=key.plan.value, provider="activation_key",
            amount=0.0, expires_at=expires.strftime("%d/%m/%Y"),
        )
    except Exception as e:
        print(f"[EMAIL] {e}")

    return {"message": f"Cuenta activada por {key.duration_days} días", "expires_at": expires.isoformat()}


# ============================================================================
# STRIPE
# ============================================================================

@router.post("/stripe/create-checkout")
async def create_stripe_checkout(
    data: CreateCheckoutRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if not settings.STRIPE_SECRET_KEY:
        raise HTTPException(status_code=503, detail="Stripe no configurado")

    try:
        import stripe
        stripe.api_key = settings.STRIPE_SECRET_KEY

        # Usar STRIPE_PRICE_ID (único price configurado)
        price_id = settings.STRIPE_PRICE_ID
        if not price_id:
            raise HTTPException(status_code=400, detail="STRIPE_PRICE_ID no configurado")

        base_url = settings.APP_BASE_URL
        session = stripe.checkout.Session.create(
            customer_email=user.email,
            payment_method_types=["card"],
            line_items=[{"price": price_id, "quantity": 1}],
            mode="subscription",
            success_url=f"{base_url}/dashboard?payment=success",
            cancel_url=f"{base_url}/#pricing?payment=cancelled",
            metadata={"user_id": str(user.id), "plan": data.plan},
        )
        return {"checkout_url": session.url, "session_id": session.id}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/stripe/webhook")
async def stripe_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    if not settings.STRIPE_SECRET_KEY:
        raise HTTPException(status_code=503, detail="Stripe no configurado")

    import stripe
    stripe.api_key = settings.STRIPE_SECRET_KEY

    payload = await request.body()
    sig = request.headers.get("stripe-signature", "")

    try:
        event = stripe.Webhook.construct_event(payload, sig, settings.STRIPE_WEBHOOK_SECRET or "")
    except Exception:
        raise HTTPException(status_code=400, detail="Firma inválida")

    if event["type"] == "checkout.session.completed":
        session = event["data"]["object"]
        user_id = int(session["metadata"]["user_id"])
        plan_str = session["metadata"].get("plan", "monthly")

        user = await db.get(User, user_id)
        if user:
            user.membership_status = MembershipStatus.ACTIVE
            sub_r = await db.execute(select(Subscription).where(Subscription.user_id == user_id))
            sub = sub_r.scalar_one_or_none()
            now = datetime.now(timezone.utc)
            if not sub:
                sub = Subscription(user_id=user_id)
                db.add(sub)
            sub.plan = PlanType.YEARLY if plan_str == "yearly" else PlanType.MONTHLY
            sub.provider = PaymentProvider.STRIPE
            sub.stripe_customer_id = session.get("customer")
            sub.stripe_subscription_id = session.get("subscription")
            sub.starts_at = now
            sub.is_active = True

            amount = (session.get("amount_total") or 0) / 100
            payment = Payment(
                user_id=user_id, provider=PaymentProvider.STRIPE,
                provider_payment_id=session["id"],
                amount=amount, currency=(session.get("currency") or "usd").upper(),
                status="succeeded",
            )
            db.add(payment)
            await db.commit()

            try:
                from app.services.email import send_subscription_confirmed
                send_subscription_confirmed(
                    to_email=user.email, full_name=user.full_name,
                    plan=sub.plan.value, provider="stripe",
                    amount=amount, currency=payment.currency,
                )
            except Exception as e:
                print(f"[EMAIL] {e}")

    elif event["type"] == "customer.subscription.deleted":
        sub_data = event["data"]["object"]
        sub_r = await db.execute(
            select(Subscription).where(Subscription.stripe_subscription_id == sub_data["id"])
        )
        sub = sub_r.scalar_one_or_none()
        if sub:
            sub.is_active = False
            sub.cancelled_at = datetime.now(timezone.utc)
            user = await db.get(User, sub.user_id)
            if user:
                user.membership_status = MembershipStatus.CANCELLED
                try:
                    from app.services.email import send_subscription_cancelled
                    send_subscription_cancelled(to_email=user.email, full_name=user.full_name)
                except Exception as e:
                    print(f"[EMAIL] {e}")
            await db.commit()

    return {"received": True}


# ============================================================================
# PAYPAL
# ============================================================================

@router.post("/paypal/create-subscription")
async def create_paypal_subscription(
    data: CreateCheckoutRequest,
    user: User = Depends(get_current_user),
):
    """
    Genera una URL de suscripción de PayPal.
    El Plan ID se obtiene dinámicamente de la API de PayPal
    buscando planes activos. Si no existe, se crea uno nuevo.
    """
    if not settings.PAYPAL_CLIENT_ID or not settings.PAYPAL_CLIENT_SECRET:
        raise HTTPException(status_code=503, detail="PayPal no configurado")

    try:
        token = await _paypal_access_token()
        plan_id = await _paypal_get_or_create_plan(token, data.plan)

        base = "https://api-m.paypal.com" if settings.PAYPAL_MODE == "live" else "https://api-m.sandbox.paypal.com"
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

        body = {
            "plan_id": plan_id,
            "subscriber": {"email_address": user.email},
            "application_context": {
                "return_url": f"{settings.APP_BASE_URL}/dashboard?payment=success&provider=paypal",
                "cancel_url": f"{settings.APP_BASE_URL}/#pricing?payment=cancelled",
                "brand_name": "GlucoWise",
                "user_action": "SUBSCRIBE_NOW",
            },
        }

        async with httpx.AsyncClient() as client:
            r = await client.post(f"{base}/v1/billing/subscriptions", headers=headers, json=body)
            r.raise_for_status()
            resp = r.json()

        approve_url = next((l["href"] for l in resp.get("links", []) if l["rel"] == "approve"), None)
        return {"approve_url": approve_url, "subscription_id": resp["id"]}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/paypal/webhook")
async def paypal_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    """
    Webhook de PayPal para eventos de suscripción.
    Configura en developer.paypal.com los eventos:
      BILLING.SUBSCRIPTION.ACTIVATED
      BILLING.SUBSCRIPTION.CANCELLED
      BILLING.SUBSCRIPTION.EXPIRED
      PAYMENT.SALE.COMPLETED
    """
    try:
        event = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="JSON inválido")

    event_type = event.get("event_type", "")
    resource = event.get("resource", {})

    if event_type == "BILLING.SUBSCRIPTION.ACTIVATED":
        sub_id = resource.get("id")
        subscriber_email = resource.get("subscriber", {}).get("email_address", "")

        # Buscar usuario por email
        from sqlalchemy import select as sa_select
        from app.models.user import User as UserModel
        r = await db.execute(sa_select(UserModel).where(UserModel.email == subscriber_email))
        user = r.scalar_one_or_none()
        if user:
            user.membership_status = MembershipStatus.ACTIVE
            sub_r = await db.execute(select(Subscription).where(Subscription.user_id == user.id))
            sub = sub_r.scalar_one_or_none()
            now = datetime.now(timezone.utc)
            if not sub:
                sub = Subscription(user_id=user.id)
                db.add(sub)
            sub.plan = PlanType.MONTHLY
            sub.provider = PaymentProvider.PAYPAL
            sub.paypal_subscription_id = sub_id
            sub.starts_at = now
            sub.is_active = True
            await db.commit()

            try:
                from app.services.email import send_subscription_confirmed
                send_subscription_confirmed(
                    to_email=user.email, full_name=user.full_name,
                    plan="monthly", provider="paypal", amount=9.99,
                )
            except Exception as e:
                print(f"[EMAIL] {e}")

    elif event_type in ("BILLING.SUBSCRIPTION.CANCELLED", "BILLING.SUBSCRIPTION.EXPIRED"):
        sub_id = resource.get("id")
        sub_r = await db.execute(
            select(Subscription).where(Subscription.paypal_subscription_id == sub_id)
        )
        sub = sub_r.scalar_one_or_none()
        if sub:
            sub.is_active = False
            sub.cancelled_at = datetime.now(timezone.utc)
            user = await db.get(User, sub.user_id)
            if user:
                user.membership_status = MembershipStatus.CANCELLED
                try:
                    from app.services.email import send_subscription_cancelled
                    send_subscription_cancelled(to_email=user.email, full_name=user.full_name)
                except Exception as e:
                    print(f"[EMAIL] {e}")
            await db.commit()

    elif event_type == "PAYMENT.SALE.COMPLETED":
        amount = float(resource.get("amount", {}).get("total", 0))
        currency = resource.get("amount", {}).get("currency", "USD")
        txn_id = resource.get("id", "")
        billing_agreement_id = resource.get("billing_agreement_id", "")

        sub_r = await db.execute(
            select(Subscription).where(Subscription.paypal_subscription_id == billing_agreement_id)
        )
        sub = sub_r.scalar_one_or_none()
        if sub:
            payment = Payment(
                user_id=sub.user_id, provider=PaymentProvider.PAYPAL,
                provider_payment_id=txn_id, amount=amount, currency=currency,
                status="succeeded",
            )
            db.add(payment)
            await db.commit()

            user = await db.get(User, sub.user_id)
            if user:
                try:
                    from app.services.email import send_payment_receipt
                    send_payment_receipt(
                        to_email=user.email, full_name=user.full_name,
                        amount=amount, currency=currency,
                        provider="paypal", transaction_id=txn_id,
                    )
                except Exception as e:
                    print(f"[EMAIL] {e}")

    return {"received": True}


@router.get("/trial-info")
async def get_trial_info():
    return {"trial_days": settings.TRIAL_DAYS}
