"""
============================================================================
GlucoWise - Servicio de Correo Electrónico
============================================================================
"""

import smtplib
import ssl
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime
from typing import Optional

from app.core.config import get_settings

settings = get_settings()


def _build_base_html(title: str, body_html: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8"/>
  <meta name="viewport" content="width=device-width,initial-scale=1.0"/>
  <title>{title}</title>
</head>
<body style="margin:0;padding:0;background:#f4f6f9;font-family:Arial,sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" style="background:#f4f6f9;padding:32px 0;">
    <tr><td align="center">
      <table width="600" cellpadding="0" cellspacing="0" style="background:#fff;border-radius:12px;overflow:hidden;box-shadow:0 2px 8px rgba(0,0,0,.08);">
        <tr>
          <td style="background:linear-gradient(135deg,#1565C0,#0D47A1);padding:32px 40px;text-align:center;">
            <h1 style="margin:0;color:#fff;font-size:26px;font-weight:700;">💙 GlucoWise</h1>
            <p style="margin:4px 0 0;color:#90CAF9;font-size:13px;">Gestión inteligente de diabetes</p>
          </td>
        </tr>
        <tr><td style="padding:40px;">{body_html}</td></tr>
        <tr>
          <td style="background:#f8f9fa;padding:24px 40px;text-align:center;border-top:1px solid #e9ecef;">
            <p style="margin:0;color:#6c757d;font-size:12px;">
              © {datetime.now().year} GlucoWise &nbsp;·&nbsp;
              <a href="{settings.APP_BASE_URL}" style="color:#1565C0;text-decoration:none;">Sitio web</a>
            </p>
          </td>
        </tr>
      </table>
    </td></tr>
  </table>
</body>
</html>"""


def _send(to_email: str, subject: str, html_body: str, plain_body: str = "") -> bool:
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"{settings.MAIL_FROM_NAME} <{settings.MAIL_USERNAME}>"
    msg["To"] = to_email
    if plain_body:
        msg.attach(MIMEText(plain_body, "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html", "utf-8"))
    try:
        if settings.MAIL_USE_SSL:
            ctx = ssl.create_default_context()
            with smtplib.SMTP_SSL(settings.MAIL_SERVER, settings.MAIL_PORT, context=ctx) as s:
                s.login(settings.MAIL_USERNAME, settings.MAIL_PASSWORD)
                s.sendmail(settings.MAIL_USERNAME, to_email, msg.as_string())
        else:
            with smtplib.SMTP(settings.MAIL_SERVER, settings.MAIL_PORT) as s:
                if settings.MAIL_USE_TLS:
                    s.starttls()
                s.login(settings.MAIL_USERNAME, settings.MAIL_PASSWORD)
                s.sendmail(settings.MAIL_USERNAME, to_email, msg.as_string())
        return True
    except Exception as e:
        print(f"[EMAIL ERROR] {to_email}: {e}")
        return False


def send_welcome(to_email: str, full_name: str, trial_days: int = 14) -> bool:
    n = full_name.split()[0]
    body = f"""
      <h2 style="color:#1565C0;margin:0 0 16px;">¡Bienvenido/a, {n}! 🎉</h2>
      <p style="color:#495057;font-size:15px;line-height:1.6;">
        Tu cuenta de <strong>GlucoWise</strong> fue creada exitosamente.
        Tienes <strong style="color:#1565C0;">{trial_days} días de acceso gratuito</strong>.
      </p>
      <div style="background:#e3f2fd;border-left:4px solid #1565C0;padding:16px 20px;border-radius:4px;margin:24px 0;">
        <p style="margin:0 0 8px;color:#0D47A1;font-weight:600;">¿Qué puedes hacer ahora?</p>
        <ul style="margin:0;padding-left:18px;color:#1565C0;font-size:14px;line-height:1.8;">
          <li>📊 Registrar lecturas de glucosa</li>
          <li>🍽️ Rastrear comidas y su impacto glucémico</li>
          <li>🤖 Recibir recomendaciones personalizadas con IA</li>
          <li>📄 Exportar reportes para tu médico</li>
        </ul>
      </div>
      <div style="text-align:center;margin:32px 0;">
        <a href="{settings.APP_BASE_URL}/dashboard"
           style="background:#1565C0;color:#fff;padding:14px 32px;border-radius:8px;text-decoration:none;font-weight:700;font-size:15px;display:inline-block;">
          Ir a mi Dashboard →
        </a>
      </div>"""
    return _send(to_email, f"¡Bienvenido/a a GlucoWise, {n}! 💙",
                 _build_base_html("Bienvenido a GlucoWise", body))


def send_subscription_confirmed(
    to_email: str, full_name: str, plan: str,
    provider: str, amount: float, currency: str = "USD",
    expires_at: Optional[str] = None,
) -> bool:
    n = full_name.split()[0]
    prov = "PayPal" if "paypal" in provider.lower() else "Stripe"
    plan_label = {"monthly": "Mensual", "yearly": "Anual", "lifetime": "Vitalicio"}.get(plan.lower(), plan)
    exp = f"<tr><td style='color:#555;font-size:14px;padding:4px 0;'>Válido hasta:</td><td style='text-align:right;font-weight:700;'>{expires_at}</td></tr>" if expires_at else ""
    body = f"""
      <h2 style="color:#2e7d32;margin:0 0 16px;">✅ ¡Suscripción activada!</h2>
      <p style="color:#495057;font-size:15px;">Hola <strong>{n}</strong>, tu pago fue procesado correctamente.</p>
      <div style="background:#f1f8e9;border:1px solid #a5d6a7;border-radius:8px;padding:20px;margin:24px 0;">
        <table width="100%" cellpadding="0" cellspacing="0">
          <tr><td style="color:#555;font-size:14px;padding:4px 0;">Plan:</td><td style="text-align:right;font-weight:700;color:#2e7d32;">{plan_label}</td></tr>
          <tr><td style="color:#555;font-size:14px;padding:4px 0;">Monto:</td><td style="text-align:right;font-weight:700;">{currency} ${amount:.2f}</td></tr>
          <tr><td style="color:#555;font-size:14px;padding:4px 0;">Método:</td><td style="text-align:right;">{prov}</td></tr>
          {exp}
        </table>
      </div>
      <div style="text-align:center;margin:32px 0;">
        <a href="{settings.APP_BASE_URL}/dashboard"
           style="background:#2e7d32;color:#fff;padding:14px 32px;border-radius:8px;text-decoration:none;font-weight:700;font-size:15px;display:inline-block;">
          Ir a mi Dashboard →
        </a>
      </div>
      <p style="color:#6c757d;font-size:13px;">Guarda este correo como comprobante.</p>"""
    return _send(to_email, "✅ Suscripción GlucoWise activada",
                 _build_base_html("Suscripción activada", body))


def send_subscription_cancelled(to_email: str, full_name: str, ends_at: Optional[str] = None) -> bool:
    n = full_name.split()[0]
    ends = f"Tu acceso se mantiene activo hasta el <strong>{ends_at}</strong>." if ends_at else "Tu acceso fue cancelado."
    body = f"""
      <h2 style="color:#c62828;margin:0 0 16px;">Suscripción cancelada</h2>
      <p style="color:#495057;font-size:15px;">Hola <strong>{n}</strong>, hemos procesado la cancelación de tu suscripción.</p>
      <p style="color:#495057;font-size:15px;">{ends}</p>
      <div style="background:#fff3e0;border-left:4px solid #ef6c00;padding:16px 20px;border-radius:4px;margin:24px 0;">
        <p style="margin:0;color:#e65100;font-size:14px;">¿Fue un error? Responde este correo y revisamos tu caso.</p>
      </div>
      <div style="text-align:center;margin:32px 0;">
        <a href="{settings.APP_BASE_URL}/#pricing"
           style="background:#1565C0;color:#fff;padding:14px 32px;border-radius:8px;text-decoration:none;font-weight:700;font-size:15px;display:inline-block;">
          Reactivar suscripción
        </a>
      </div>"""
    return _send(to_email, "Tu suscripción a GlucoWise fue cancelada",
                 _build_base_html("Suscripción cancelada", body))


def send_trial_expiring(to_email: str, full_name: str, days_left: int) -> bool:
    n = full_name.split()[0]
    body = f"""
      <h2 style="color:#e65100;margin:0 0 16px;">⏳ Tu prueba termina en {days_left} días</h2>
      <p style="color:#495057;font-size:15px;">
        Hola <strong>{n}</strong>, tu acceso gratuito a GlucoWise vence pronto.
        Suscríbete ahora para no perder tu historial.
      </p>
      <div style="text-align:center;margin:32px 0;">
        <a href="{settings.APP_BASE_URL}/#pricing"
           style="background:#e65100;color:#fff;padding:14px 32px;border-radius:8px;text-decoration:none;font-weight:700;font-size:15px;display:inline-block;">
          Ver planes y precios →
        </a>
      </div>"""
    return _send(to_email, f"⏳ Tu prueba vence en {days_left} días — GlucoWise",
                 _build_base_html("Trial por vencer", body))


def send_password_reset(to_email: str, full_name: str, reset_token: str) -> bool:
    n = full_name.split()[0]
    url = f"{settings.APP_BASE_URL}/reset-password?token={reset_token}"
    body = f"""
      <h2 style="color:#1565C0;margin:0 0 16px;">Restablece tu contraseña</h2>
      <p style="color:#495057;font-size:15px;">
        Hola <strong>{n}</strong>, recibimos una solicitud para cambiar tu contraseña.
        El enlace es válido por <strong>30 minutos</strong>.
      </p>
      <div style="text-align:center;margin:32px 0;">
        <a href="{url}"
           style="background:#1565C0;color:#fff;padding:14px 32px;border-radius:8px;text-decoration:none;font-weight:700;font-size:15px;display:inline-block;">
          Restablecer contraseña →
        </a>
      </div>
      <div style="background:#fff3e0;border-left:4px solid #ef6c00;padding:16px 20px;border-radius:4px;">
        <p style="margin:0;color:#e65100;font-size:13px;">Si no solicitaste este cambio, ignora este correo.</p>
      </div>"""
    return _send(to_email, "Restablece tu contraseña de GlucoWise",
                 _build_base_html("Restablecer contraseña", body))


def send_hypoglycemia_alert(
    to_email: str, contact_name: str, patient_name: str,
    glucose_value: float, recorded_at: str,
) -> bool:
    body = f"""
      <h2 style="color:#c62828;margin:0 0 16px;">🚨 Alerta de hipoglucemia — {patient_name}</h2>
      <p style="color:#495057;font-size:15px;">
        Hola <strong>{contact_name}</strong>, eres el contacto de emergencia de <strong>{patient_name}</strong>.
      </p>
      <div style="background:#ffebee;border:2px solid #ef9a9a;border-radius:8px;padding:20px;margin:24px 0;text-align:center;">
        <p style="margin:0;color:#b71c1c;font-size:40px;font-weight:700;">{glucose_value} mg/dL</p>
        <p style="margin:4px 0 0;color:#c62828;font-size:14px;">Registrado: {recorded_at}</p>
      </div>
      <p style="color:#495057;font-size:15px;">
        Un nivel inferior a 54 mg/dL indica <strong>hipoglucemia severa</strong>.
        Contacta a <strong>{patient_name}</strong> de inmediato o llama a servicios de emergencia.
      </p>"""
    return _send(to_email, f"🚨 Alerta: glucosa baja de {patient_name}",
                 _build_base_html("Alerta hipoglucemia", body))


def send_payment_receipt(
    to_email: str, full_name: str, amount: float,
    currency: str, provider: str, transaction_id: str,
) -> bool:
    n = full_name.split()[0]
    prov = "PayPal" if "paypal" in provider.lower() else "Stripe"
    body = f"""
      <h2 style="color:#1565C0;margin:0 0 16px;">Recibo de pago</h2>
      <p style="color:#495057;font-size:15px;">Hola <strong>{n}</strong>, aquí está el recibo de tu último pago.</p>
      <div style="background:#f8f9fa;border:1px solid #dee2e6;border-radius:8px;padding:20px;margin:24px 0;">
        <table width="100%" cellpadding="0" cellspacing="0">
          <tr><td style="color:#555;font-size:14px;padding:6px 0;border-bottom:1px solid #e9ecef;">Monto</td>
              <td style="text-align:right;font-weight:700;font-size:16px;padding:6px 0;border-bottom:1px solid #e9ecef;">{currency} ${amount:.2f}</td></tr>
          <tr><td style="color:#555;font-size:14px;padding:6px 0;">Método</td>
              <td style="text-align:right;padding:6px 0;">{prov}</td></tr>
          <tr><td style="color:#555;font-size:14px;padding:6px 0;">ID transacción</td>
              <td style="text-align:right;font-family:monospace;font-size:12px;padding:6px 0;">{transaction_id}</td></tr>
          <tr><td style="color:#555;font-size:14px;padding:6px 0;">Fecha</td>
              <td style="text-align:right;padding:6px 0;">{datetime.now().strftime("%d/%m/%Y %H:%M")}</td></tr>
        </table>
      </div>"""
    return _send(to_email, f"Recibo de pago GlucoWise — {currency} ${amount:.2f}",
                 _build_base_html("Recibo de pago", body))
