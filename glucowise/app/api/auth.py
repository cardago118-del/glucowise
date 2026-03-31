"""
============================================================================
GlucoWise - API de Autenticación
============================================================================
Endpoints:
- POST /api/auth/register → Registro con encuesta obligatoria
- POST /api/auth/login → Login con JWT
- GET  /api/auth/me → Perfil del usuario autenticado
- POST /api/auth/activate-key → Activar cuenta con código
============================================================================
"""

from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status, Response, Request
from pydantic import BaseModel, EmailStr, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.config import get_settings
from app.core.security import (
    hash_password, verify_password, create_access_token,
    decode_access_token, generate_csrf_token,
)
from app.models.user import User, MembershipStatus, UserRole

router = APIRouter(prefix="/api/auth", tags=["auth"])
settings = get_settings()


# ============================================================================
# SCHEMAS (Pydantic)
# ============================================================================

class RegisterRequest(BaseModel):
    email: EmailStr
    password: str
    full_name: str
    phone: Optional[str] = None

    @field_validator("password")
    @classmethod
    def password_strength(cls, v):
        if len(v) < 8:
            raise ValueError("La contraseña debe tener al menos 8 caracteres")
        if not any(c.isdigit() for c in v):
            raise ValueError("La contraseña debe contener al menos un número")
        return v


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class ActivateKeyRequest(BaseModel):
    key: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: int
    role: str


class UserResponse(BaseModel):
    id: int
    email: str
    full_name: str
    membership_status: str
    has_completed_survey: bool
    has_completed_tour: bool
    trial_ends_at: Optional[datetime] = None


# ============================================================================
# DEPENDENCY: Obtener usuario actual desde JWT
# ============================================================================

async def get_current_user(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> User:
    """
    Extrae el JWT del header Authorization o de la cookie 'access_token'.
    DECISIÓN: Soportamos ambos métodos para compatibilidad con
    API clients (header) y navegador (cookie httpOnly).
    """
    token = None
    
    # Intentar header Authorization
    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.startswith("Bearer "):
        token = auth_header[7:]
    
    # Intentar cookie
    if not token:
        token = request.cookies.get("access_token")
    
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="No autenticado",
        )
    
    payload = decode_access_token(token)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token inválido o expirado",
        )
    
    user = await db.get(User, int(payload["sub"]))
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario no encontrado o desactivado",
        )
    
    return user


async def require_admin(user: User = Depends(get_current_user)) -> User:
    """Dependency que requiere rol de admin."""
    if user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso denegado: se requiere rol de administrador",
        )
    return user


# ============================================================================
# ENDPOINTS
# ============================================================================

@router.post("/register", response_model=TokenResponse, status_code=201)
async def register(data: RegisterRequest, response: Response, db: AsyncSession = Depends(get_db)):
    """
    Registro de nuevo usuario.
    FLUJO: Crear usuario → Asignar trial → Generar JWT → Redirigir a encuesta
    """
    # Verificar email único
    existing = await db.execute(select(User).where(User.email == data.email))
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Este email ya está registrado",
        )
    
    # Crear usuario con trial
    user = User(
        email=data.email,
        password_hash=hash_password(data.password),
        full_name=data.full_name,
        phone=data.phone,
        membership_status=MembershipStatus.TRIAL,
        trial_ends_at=datetime.now(timezone.utc) + timedelta(days=settings.TRIAL_DAYS),
    )
    db.add(user)
    await db.flush()  # Para obtener el ID
    
    # Generar JWT
    token = create_access_token(user.id, user.role.value)
    
    # Cookie httpOnly para el navegador (más seguro que localStorage)
    response.set_cookie(
        key="access_token",
        value=token,
        httponly=True,
        secure=settings.is_production,
        samesite="lax",
        max_age=settings.JWT_EXPIRATION_MINUTES * 60,
    )
    
    await db.commit()
    
    return TokenResponse(
        access_token=token,
        user_id=user.id,
        role=user.role.value,
    )


@router.post("/login", response_model=TokenResponse)
async def login(data: LoginRequest, response: Response, db: AsyncSession = Depends(get_db)):
    """Login con email y contraseña."""
    result = await db.execute(select(User).where(User.email == data.email))
    user = result.scalar_one_or_none()
    
    if not user or not verify_password(data.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenciales inválidas",
        )
    
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cuenta desactivada",
        )
    
    token = create_access_token(user.id, user.role.value)
    
    response.set_cookie(
        key="access_token",
        value=token,
        httponly=True,
        secure=settings.is_production,
        samesite="lax",
        max_age=settings.JWT_EXPIRATION_MINUTES * 60,
    )
    
    return TokenResponse(
        access_token=token,
        user_id=user.id,
        role=user.role.value,
    )


@router.get("/me", response_model=UserResponse)
async def get_me(user: User = Depends(get_current_user)):
    """Obtener perfil del usuario autenticado."""
    return UserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        membership_status=user.membership_status.value,
        has_completed_survey=user.has_completed_survey,
        has_completed_tour=user.has_completed_tour,
        trial_ends_at=user.trial_ends_at,
    )


@router.post("/logout")
async def logout(response: Response):
    """Cerrar sesión eliminando la cookie."""
    response.delete_cookie("access_token")
    return {"message": "Sesión cerrada"}
