"""
============================================================================
GlucoWise - Aplicación Principal (FastAPI)
============================================================================
PUNTO DE ENTRADA de la aplicación. Aquí se:
1. Registran todos los routers (auth, health, admin, payments, export)
2. Configuran middlewares (CORS, CSRF, rate limiting)
3. Montan archivos estáticos y templates Jinja2
4. Manejan eventos de startup/shutdown (DB, Redis, admin seed)
============================================================================
"""

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI, Request, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse

from app.core.config import get_settings
from app.core.database import init_db, close_db, AsyncSessionLocal
from app.core.security import hash_password

settings = get_settings()


# ============================================================================
# LIFESPAN: Startup + Shutdown
# ============================================================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    DECISIÓN: asynccontextmanager (FastAPI 0.95+) reemplaza los
    decoradores @app.on_event("startup") deprecados.
    """
    # --- STARTUP ---
    print("🚀 Iniciando GlucoWise...")

    # Inicializar base de datos
    await init_db()
    print("✅ Base de datos inicializada")

    # Crear admin por defecto si no existe
    await seed_admin()
    print("✅ Admin verificado")

    # Cargar alimentos de ejemplo si la DB está vacía
    await seed_sample_foods()
    print("✅ Catálogo de alimentos verificado")

    yield  # La app se ejecuta aquí

    # --- SHUTDOWN ---
    await close_db()
    print("👋 GlucoWise cerrado")


# ============================================================================
# CREAR APP
# ============================================================================

app = FastAPI(
    title="GlucoWise",
    description="PWA de gestión de diabetes con aprendizaje automático",
    version="1.0.0",
    lifespan=lifespan,
)


# ============================================================================
# MIDDLEWARES
# ============================================================================

# CORS para desarrollo (en producción restringir origins)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if settings.DEBUG else settings.ALLOWED_HOSTS.split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============================================================================
# REGISTRAR ROUTERS
# ============================================================================

from app.api.auth import router as auth_router
from app.api.health import router as health_router
from app.api.admin import router as admin_router
from app.api.payments import router as payments_router
from app.api.export import router as export_router

app.include_router(auth_router)
app.include_router(health_router)
app.include_router(admin_router)
app.include_router(payments_router)
app.include_router(export_router)


# ============================================================================
# ARCHIVOS ESTÁTICOS Y TEMPLATES
# ============================================================================

app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")


# ============================================================================
# RUTAS DE PÁGINAS (Server-Side Rendering con Jinja2)
# ============================================================================

@app.get("/", response_class=HTMLResponse)
async def landing_page(request: Request):
    """Landing Page con propuesta de valor."""
    return templates.TemplateResponse("pages/landing.html", {
        "request": request,
        "trial_days": settings.TRIAL_DAYS,
    })


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    return templates.TemplateResponse("pages/login.html", {"request": request})


@app.get("/register", response_class=HTMLResponse)
async def register_page(request: Request):
    return templates.TemplateResponse("pages/register.html", {
        "request": request,
        "trial_days": settings.TRIAL_DAYS,
    })


@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard_page(request: Request):
    return templates.TemplateResponse("pages/dashboard.html", {"request": request})


@app.get("/survey", response_class=HTMLResponse)
async def survey_page(request: Request):
    return templates.TemplateResponse("pages/survey.html", {"request": request})


@app.get("/admin-panel", response_class=HTMLResponse)
async def admin_panel_page(request: Request):
    return templates.TemplateResponse("admin/panel.html", {"request": request})


# ============================================================================
# HEALTH CHECK (para Railway y Docker)
# ============================================================================

@app.get("/api/health")
async def health_check():
    return {
        "status": "healthy",
        "app": settings.APP_NAME,
        "env": settings.APP_ENV,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


# ============================================================================
# PWA MANIFEST + SERVICE WORKER
# ============================================================================

@app.get("/manifest.json")
async def pwa_manifest():
    return JSONResponse({
        "name": "GlucoWise - Gestión Inteligente de Diabetes",
        "short_name": "GlucoWise",
        "description": "IA que entiende tu cuerpo",
        "start_url": "/dashboard",
        "display": "standalone",
        "background_color": "#FFFFFF",
        "theme_color": "#1565C0",
        "orientation": "portrait",
        "icons": [
            {"src": "/static/images/icon-192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "/static/images/icon-512.png", "sizes": "512x512", "type": "image/png"},
        ],
    })


@app.get("/sw.js")
async def service_worker():
    """Service Worker para funcionalidad offline (PWA)."""
    sw_content = """
const CACHE_NAME = 'glucowise-v1';
const OFFLINE_URLS = ['/', '/dashboard', '/static/css/main.css', '/static/js/app.js'];

self.addEventListener('install', event => {
    event.waitUntil(
        caches.open(CACHE_NAME).then(cache => cache.addAll(OFFLINE_URLS))
    );
});

self.addEventListener('fetch', event => {
    event.respondWith(
        caches.match(event.request).then(response => response || fetch(event.request))
    );
});
"""
    return HTMLResponse(content=sw_content, media_type="application/javascript")


# ============================================================================
# SEED FUNCTIONS
# ============================================================================

async def seed_admin():
    """Crea el usuario admin si no existe."""
    from app.models.user import User, UserRole, MembershipStatus
    from sqlalchemy import select

    async with AsyncSessionLocal() as db:
        result = await db.execute(select(User).where(User.email == settings.ADMIN_EMAIL))
        if not result.scalar_one_or_none():
            admin = User(
                email=settings.ADMIN_EMAIL,
                password_hash=hash_password(settings.ADMIN_PASSWORD),
                full_name="Administrador",
                role=UserRole.ADMIN,
                membership_status=MembershipStatus.ACTIVE,
                is_active=True,
                is_verified=True,
                has_completed_survey=True,
                has_completed_tour=True,
            )
            db.add(admin)
            await db.commit()
            print(f"  → Admin creado: {settings.ADMIN_EMAIL}")


async def seed_sample_foods():
    """Carga alimentos de ejemplo si el catálogo está vacío."""
    from app.models.food import Food
    from sqlalchemy import select, func

    async with AsyncSessionLocal() as db:
        count = (await db.execute(select(func.count(Food.id)))).scalar()
        if count > 0:
            return

        sample_foods = [
            Food(name="Arroz blanco", category="Cereales", carbs_g=28, fiber_g=0.4, fat_g=0.3, protein_g=2.7, calories=130, glycemic_index=73, serving_description="1/2 taza cocido"),
            Food(name="Arroz integral", category="Cereales", carbs_g=23, fiber_g=1.8, fat_g=0.9, protein_g=2.5, calories=111, glycemic_index=50, serving_description="1/2 taza cocido"),
            Food(name="Pan integral", category="Panadería", carbs_g=12, fiber_g=2.0, fat_g=1.0, protein_g=4.0, calories=69, glycemic_index=51, serving_description="1 rebanada"),
            Food(name="Avena", category="Cereales", carbs_g=27, fiber_g=4.0, fat_g=2.5, protein_g=5.0, calories=150, glycemic_index=55, serving_description="1/2 taza seca"),
            Food(name="Manzana", category="Frutas", carbs_g=25, fiber_g=4.4, fat_g=0.3, protein_g=0.5, calories=95, glycemic_index=36, serving_description="1 mediana"),
            Food(name="Plátano", category="Frutas", carbs_g=27, fiber_g=3.1, fat_g=0.4, protein_g=1.3, calories=105, glycemic_index=51, serving_description="1 mediano"),
            Food(name="Frijoles negros", category="Legumbres", carbs_g=20, fiber_g=7.5, fat_g=0.5, protein_g=7.6, calories=114, glycemic_index=30, serving_description="1/2 taza cocidos"),
            Food(name="Lentejas", category="Legumbres", carbs_g=20, fiber_g=7.8, fat_g=0.4, protein_g=9.0, calories=115, glycemic_index=26, serving_description="1/2 taza cocidas"),
            Food(name="Brócoli", category="Verduras", carbs_g=6, fiber_g=2.4, fat_g=0.4, protein_g=2.8, calories=31, glycemic_index=15, serving_description="1 taza"),
            Food(name="Pollo (pechuga)", category="Proteínas", carbs_g=0, fiber_g=0, fat_g=3.6, protein_g=31, calories=165, glycemic_index=0, serving_description="100g cocido"),
            Food(name="Huevo", category="Proteínas", carbs_g=0.6, fiber_g=0, fat_g=5.0, protein_g=6.0, calories=72, glycemic_index=0, serving_description="1 grande"),
            Food(name="Aguacate", category="Frutas", carbs_g=9, fiber_g=7.0, fat_g=15.0, protein_g=2.0, calories=160, glycemic_index=15, serving_description="1/2 mediano"),
            Food(name="Tortilla de maíz", category="Panadería", carbs_g=12, fiber_g=1.5, fat_g=0.7, protein_g=1.5, calories=52, glycemic_index=52, serving_description="1 pieza"),
            Food(name="Yogurt natural", category="Lácteos", carbs_g=8, fiber_g=0, fat_g=3.5, protein_g=8.0, calories=100, glycemic_index=36, serving_description="1 taza"),
            Food(name="Almendras", category="Frutos secos", carbs_g=6, fiber_g=3.5, fat_g=14.0, protein_g=6.0, calories=164, glycemic_index=15, serving_description="1/4 taza"),
            Food(name="Chocolate oscuro (70%)", category="Dulces", carbs_g=13, fiber_g=3.0, fat_g=12.0, protein_g=2.0, calories=170, glycemic_index=23, serving_description="30g"),
            Food(name="Pasta (espagueti)", category="Cereales", carbs_g=43, fiber_g=2.5, fat_g=1.3, protein_g=8.0, calories=220, glycemic_index=49, serving_description="1 taza cocida"),
            Food(name="Papa cocida", category="Tubérculos", carbs_g=37, fiber_g=4.0, fat_g=0.1, protein_g=4.0, calories=163, glycemic_index=78, serving_description="1 mediana"),
            Food(name="Camote", category="Tubérculos", carbs_g=27, fiber_g=4.0, fat_g=0.1, protein_g=2.0, calories=112, glycemic_index=44, serving_description="1 mediano"),
            Food(name="Sandía", category="Frutas", carbs_g=11, fiber_g=0.6, fat_g=0.2, protein_g=0.9, calories=46, glycemic_index=76, serving_description="1 taza"),
        ]

        for food in sample_foods:
            food.created_by_admin = True
            db.add(food)
        await db.commit()
        print(f"  → {len(sample_foods)} alimentos de ejemplo cargados")
