"""
============================================================================
GlucoWise - Módulo de Seguridad
============================================================================
DECISIONES TÉCNICAS:
1. Argon2id para hashing de contraseñas (ganador de PHC 2015, resistente
   a ataques GPU y side-channel).
2. AES-256-GCM para encriptar datos de salud (GCM provee autenticación
   integrada, detecta manipulación del ciphertext).
3. JWT con rotación de tokens para sesiones stateless.
4. CSRF tokens firmados con HMAC-SHA256.
============================================================================
"""

import os
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional, Any

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from jose import jwt, JWTError
from itsdangerous import URLSafeTimedSerializer

from app.core.config import get_settings

settings = get_settings()

# ============================================================================
# 1. HASHING DE CONTRASEÑAS (Argon2id)
# ============================================================================
# DECISIÓN: Argon2id combina resistencia a ataques de tradeoff (Argon2i)
# y side-channel (Argon2d). Los parámetros están calibrados para ~0.5s
# en hardware moderno, lo cual dificulta ataques de fuerza bruta.

_hasher = PasswordHasher(
    time_cost=3,        # Iteraciones (más = más lento para atacantes)
    memory_cost=65536,  # 64MB de RAM por hash (previene ataques GPU)
    parallelism=4,      # Hilos paralelos
    hash_len=32,        # Longitud del hash resultante
    salt_len=16,        # Longitud del salt aleatorio
)


def hash_password(password: str) -> str:
    """
    Genera un hash Argon2id con salt aleatorio integrado.
    El resultado incluye parámetros + salt + hash, todo en un string.
    """
    return _hasher.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    """Verifica contraseña contra hash Argon2id almacenado."""
    try:
        return _hasher.verify(hashed, password)
    except VerifyMismatchError:
        return False


# ============================================================================
# 2. ENCRIPTACIÓN AES-256-GCM (Datos de Salud)
# ============================================================================
# DECISIÓN: AES-GCM (Galois/Counter Mode) porque:
# - Provee confidencialidad Y autenticación en una sola operación
# - Detecta si alguien manipuló el dato encriptado
# - Es el estándar NIST para datos sensibles
# Los datos de glucosa, insulina y condiciones médicas se encriptan antes
# de almacenarse en PostgreSQL.

_aes_key = settings.AES_ENCRYPTION_KEY.encode("utf-8")[:32]


def encrypt_health_data(data: Any) -> str:
    """
    Encripta cualquier dato serializable a JSON con AES-256-GCM.
    Retorna: nonce(24 hex) + ciphertext(hex), separados por ':'
    
    IMPORTANTE: Cada encriptación genera un nonce único (96 bits).
    Reutilizar nonces con la misma clave rompe la seguridad de GCM.
    """
    aesgcm = AESGCM(_aes_key)
    nonce = os.urandom(12)  # 96 bits - recomendado por NIST para GCM
    plaintext = json.dumps(data).encode("utf-8")
    ciphertext = aesgcm.encrypt(nonce, plaintext, None)
    return nonce.hex() + ":" + ciphertext.hex()


def decrypt_health_data(encrypted: str) -> Any:
    """
    Desencripta datos de salud. Lanza excepción si el dato fue manipulado
    (la autenticación GCM falla).
    """
    nonce_hex, ct_hex = encrypted.split(":")
    aesgcm = AESGCM(_aes_key)
    nonce = bytes.fromhex(nonce_hex)
    ciphertext = bytes.fromhex(ct_hex)
    plaintext = aesgcm.decrypt(nonce, ciphertext, None)
    return json.loads(plaintext.decode("utf-8"))


# ============================================================================
# 3. JWT (JSON Web Tokens)
# ============================================================================
# DECISIÓN: JWT stateless permite escalar horizontalmente sin compartir
# sesiones entre servidores. Incluimos user_id y role en el payload.

def create_access_token(
    user_id: int,
    role: str = "user",
    expires_delta: Optional[timedelta] = None,
) -> str:
    """
    Genera JWT firmado con HS256.
    El token incluye: sub (user_id), role, exp (expiración), iat (emisión).
    """
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(minutes=settings.JWT_EXPIRATION_MINUTES))

    payload = {
        "sub": str(user_id),
        "role": role,
        "exp": expire,
        "iat": now,
        "jti": secrets.token_hex(16),  # ID único para invalidación futura
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> Optional[dict]:
    """
    Decodifica y valida JWT. Retorna None si es inválido o expirado.
    """
    try:
        payload = jwt.decode(
            token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM]
        )
        return payload
    except JWTError:
        return None


# ============================================================================
# 4. CSRF Protection
# ============================================================================
# DECISIÓN: Tokens firmados con HMAC para prevenir Cross-Site Request Forgery.
# Cada formulario incluye un token que se valida en el servidor.

_csrf_serializer = URLSafeTimedSerializer(settings.SECRET_KEY)


def generate_csrf_token(session_id: str) -> str:
    """Genera token CSRF vinculado a la sesión del usuario."""
    return _csrf_serializer.dumps(session_id, salt="csrf-protection")


def validate_csrf_token(token: str, session_id: str, max_age: int = 3600) -> bool:
    """
    Valida que el token CSRF corresponda a la sesión y no haya expirado.
    max_age: segundos de validez (default 1 hora).
    """
    try:
        data = _csrf_serializer.loads(token, salt="csrf-protection", max_age=max_age)
        return data == session_id
    except Exception:
        return False


# ============================================================================
# 5. Generador de Keys de Activación
# ============================================================================
# DECISIÓN: Formato legible PRO-{DURACIÓN}-{RANDOM} para facilitar
# comunicación verbal (soporte técnico, cupones impresos).

def generate_activation_key(plan: str = "PRO", duration_days: int = 90) -> str:
    """
    Genera código alfanumérico único para activar cuenta sin tarjeta.
    Formato: PRO-90-DAYS-A3F7B2C1
    """
    random_part = secrets.token_hex(4).upper()
    return f"{plan}-{duration_days}-DAYS-{random_part}"


def generate_batch_keys(plan: str, duration_days: int, count: int) -> list[str]:
    """Genera múltiples keys únicas en lote para distribución."""
    keys = set()
    while len(keys) < count:
        keys.add(generate_activation_key(plan, duration_days))
    return list(keys)
