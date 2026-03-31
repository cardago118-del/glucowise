# ============================================================================
# GlucoWise PWA - Dockerfile Optimizado para Railway
# ============================================================================
# DECISIÓN: Multi-stage build para reducir imagen final ~60%.
# Stage 1 compila dependencias con headers C (argon2, numpy).
# Stage 2 copia solo los binarios resultantes.
# ============================================================================

# --- Stage 1: Builder ---
FROM python:3.11-slim AS builder

WORKDIR /build

# Instalar dependencias del sistema para compilación
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

# --- Stage 2: Runtime ---
FROM python:3.11-slim AS runtime

# DECISIÓN: Usuario no-root por seguridad (principio de mínimo privilegio)
RUN groupadd -r glucowise && useradd -r -g glucowise -d /app -s /sbin/nologin glucowise

# Solo las librerías runtime necesarias
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copiar dependencias pre-compiladas desde builder
COPY --from=builder /install /usr/local

# Copiar código de la aplicación
COPY . .

# Crear directorios para datos persistentes
RUN mkdir -p /app/data /app/logs && chown -R glucowise:glucowise /app

USER glucowise

# Variables de entorno para producción
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=8000

# Healthcheck para Railway/Docker
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD curl -f http://localhost:${PORT}/api/health || exit 1

EXPOSE ${PORT}

# DECISIÓN: Uvicorn con workers = 2*CPU + 1 (fórmula de Gunicorn)
# Railway asigna 1 vCPU por defecto, así que 3 workers es óptimo
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "3"]
