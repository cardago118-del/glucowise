# 🩺 GlucoWise - PWA de Gestión de Diabetes con IA

> **IA que entiende tu cuerpo.** Gestión inteligente de diabetes con aprendizaje automático, predicción de picos glucémicos, y empatía digital.

---

## 📋 Stack Tecnológico

| Capa | Tecnología | Razón |
|------|-----------|-------|
| **Backend** | Python 3.11 + FastAPI | Async nativo, validación con Pydantic, docs automáticas |
| **Base de Datos** | PostgreSQL + asyncpg | ACID compliance, JSON nativo, ideal para datos médicos |
| **Caché** | Redis | Sesiones, rate limiting, caché de consultas frecuentes |
| **Frontend** | Jinja2 + Tailwind CSS + Alpine.js | SSR + reactividad ligera, sin build step |
| **ML** | NumPy + Pandas + scikit-learn | Análisis estadístico robusto con datasets pequeños |
| **Seguridad** | Argon2id + AES-256-GCM + JWT | Estándar industrial para datos de salud |
| **Pagos** | Stripe + PayPal + Keys | Máxima cobertura de métodos de pago |
| **PDF** | ReportLab | Generación server-side sin dependencias JS |
| **Deploy** | Docker + Railway | CI/CD automático con healthchecks |

---

## 🚀 Inicio Rápido

### Requisitos
- Python 3.11+
- PostgreSQL 14+
- Redis 7+

### Instalación Local

```bash
# 1. Clonar repositorio
git clone https://github.com/tu-usuario/glucowise.git
cd glucowise

# 2. Crear entorno virtual
python -m venv venv
source venv/bin/activate  # Linux/Mac
# venv\Scripts\activate   # Windows

# 3. Instalar dependencias
pip install -r requirements.txt

# 4. Configurar variables de entorno
cp .env.example .env
# Editar .env con tus credenciales de DB y Redis

# 5. Iniciar la aplicación
uvicorn app.main:app --reload --port 8000
```

Visitar: `http://localhost:8000`

### Deploy en Railway

1. Conectar repo de GitHub a Railway
2. Railway detecta el `Dockerfile` automáticamente
3. Configurar variables de entorno en Railway Dashboard:
   - `DATABASE_URL` (provisionar PostgreSQL addon)
   - `REDIS_URL` (provisionar Redis addon)
   - `SECRET_KEY` (generar con `openssl rand -hex 64`)
   - `AES_ENCRYPTION_KEY` (generar con `openssl rand -hex 16`)
4. Deploy automático con cada push a `main`

---

## 🏗️ Estructura del Proyecto

```
glucowise/
├── app/
│   ├── api/              # Endpoints REST
│   │   ├── auth.py       # Registro, login, JWT
│   │   ├── health.py     # Glucosa, alimentos, análisis
│   │   ├── admin.py      # Panel de administración
│   │   ├── payments.py   # Stripe, PayPal, Keys
│   │   └── export.py     # PDF y JSON médico
│   ├── core/             # Configuración central
│   │   ├── config.py     # Pydantic Settings
│   │   ├── database.py   # SQLAlchemy async
│   │   └── security.py   # Argon2, AES-256, JWT, CSRF
│   ├── ml/               # Motor de Machine Learning
│   │   └── engine.py     # Tendencias, etiquetado, HbA1c
│   ├── models/           # ORM (SQLAlchemy)
│   │   ├── user.py       # User + EmergencyContact
│   │   ├── health.py     # Survey, DailyLog, Glucose, Food
│   │   ├── food.py       # Catálogo de alimentos
│   │   └── subscription.py # Suscripciones y pagos
│   ├── services/         # Lógica de negocio
│   │   └── pdf_export.py # Generación de PDF médico
│   ├── templates/        # Jinja2 HTML
│   │   ├── base.html     # Layout base con Tailwind
│   │   ├── pages/        # Landing, Login, Register, Dashboard, Survey
│   │   └── admin/        # Panel de administración
│   ├── static/           # CSS, JS, imágenes
│   └── main.py           # FastAPI app + routers + lifespan
├── data/
│   └── sample_foods.json # Alimentos de ejemplo para importar
├── Dockerfile            # Multi-stage optimizado
├── railway.json          # Config de deploy Railway
├── requirements.txt      # Dependencias Python
├── alembic.ini           # Migraciones de DB
└── .env.example          # Template de variables
```

---

## 🧠 Algoritmo de ML

### 1. Análisis de Tendencias
Correlaciona cada alimento con lecturas de glucosa en una ventana de 2 horas post-prandial. Calcula el delta (post - pre) para determinar el impacto real de cada comida.

### 2. Etiquetado Automático
- **Safe**: El alimento no causa picos significativos
- **Caution**: Ha causado 1-2 picos >180 mg/dL
- **Avoid**: Ha causado 3+ picos >180 mg/dL (basado en guías ADA 2024)

### 3. Ajuste Digestivo
Si se detecta estreñimiento frecuente, el sistema filtra alimentos con fibra >5g/porción y calcula recomendación de agua (peso × 35ml según OMS).

### 4. Estimación de HbA1c
Usa la fórmula Nathan (2008): `A1C = (eAG + 46.7) / 28.7` con promedio ponderado exponencial (lecturas recientes pesan más, reflejando la biología del eritrocito).

---

## 🔐 Seguridad

- **Contraseñas**: Argon2id (ganador PHC 2015), 64MB RAM por hash
- **Datos médicos**: AES-256-GCM con nonce único por operación
- **Sesiones**: JWT + cookie httpOnly (no localStorage)
- **CSRF**: Tokens firmados con HMAC-SHA256
- **Webhooks**: Verificación de firma de Stripe

---

## 📱 PWA Features

- Service Worker para funcionamiento offline
- Manifest.json para instalación en home screen
- Mobile-first con botones >44px (WCAG 2.1)
- Tooltips explicativos en cada campo médico

---

## 🔑 Credenciales por Defecto

- **Admin**: `admin@glucowise.app` / `admin-cambiar`
- Cambiar inmediatamente en producción via `.env`

---

## 📄 Licencia

Proyecto privado. Todos los derechos reservados.
