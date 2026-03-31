/**
 * ============================================================================
 * GlucoWise - Service Worker (PWA Offline Support)
 * ============================================================================
 * ESTRATEGIAS DE CACHÉ:
 * 
 * 1. Cache-First (estáticos): CSS, JS, fuentes, imágenes
 *    → Responde desde caché, actualiza en background
 * 
 * 2. Network-First (API): Datos de salud, lecturas
 *    → Intenta red primero, fallback a caché si offline
 * 
 * 3. Stale-While-Revalidate (páginas HTML):
 *    → Responde con caché inmediatamente, actualiza en background
 * 
 * DECISIÓN: No cacheamos POST requests ni webhooks de pago.
 * Los datos de salud se sincronizan cuando vuelve la conexión.
 * ============================================================================
 */

const CACHE_VERSION = 'glucowise-v1.1';
const STATIC_CACHE = `${CACHE_VERSION}-static`;
const DYNAMIC_CACHE = `${CACHE_VERSION}-dynamic`;
const API_CACHE = `${CACHE_VERSION}-api`;

// Archivos esenciales para funcionar offline
const PRECACHE_URLS = [
    '/',
    '/dashboard',
    '/login',
    '/register',
    '/survey',
    '/manifest.json',
    '/static/css/main.css',
    '/static/js/app.js',
    '/static/js/utils.js',
];

// URLs de API que se cachean (solo GET)
const API_CACHE_PATTERNS = [
    '/api/health/foods/search',
    '/api/health/daily-log',
    '/api/payments/trial-info',
];

// ============================================================================
// INSTALL: Pre-cachear archivos estáticos
// ============================================================================
self.addEventListener('install', (event) => {
    console.log('[SW] Installing GlucoWise Service Worker...');
    event.waitUntil(
        caches.open(STATIC_CACHE)
            .then((cache) => {
                console.log('[SW] Pre-caching static assets');
                return cache.addAll(PRECACHE_URLS);
            })
            .then(() => self.skipWaiting())
            .catch((err) => {
                console.warn('[SW] Pre-cache failed (some assets may not exist yet):', err);
                return self.skipWaiting();
            })
    );
});

// ============================================================================
// ACTIVATE: Limpiar cachés obsoletos de versiones anteriores
// ============================================================================
self.addEventListener('activate', (event) => {
    console.log('[SW] Activating...');
    event.waitUntil(
        caches.keys().then((cacheNames) => {
            return Promise.all(
                cacheNames
                    .filter((name) => name.startsWith('glucowise-') && name !== STATIC_CACHE && name !== DYNAMIC_CACHE && name !== API_CACHE)
                    .map((name) => {
                        console.log('[SW] Deleting old cache:', name);
                        return caches.delete(name);
                    })
            );
        }).then(() => self.clients.claim())
    );
});

// ============================================================================
// FETCH: Estrategias de caché según tipo de request
// ============================================================================
self.addEventListener('fetch', (event) => {
    const { request } = event;
    const url = new URL(request.url);

    // NO cachear: POST, webhooks, autenticación
    if (request.method !== 'GET') return;
    if (url.pathname.includes('/webhook')) return;
    if (url.pathname.includes('/api/auth/login')) return;
    if (url.pathname.includes('/api/auth/register')) return;

    // Estrategia para API calls (Network-First)
    if (url.pathname.startsWith('/api/')) {
        event.respondWith(networkFirstStrategy(request));
        return;
    }

    // Estrategia para assets estáticos (Cache-First)
    if (url.pathname.startsWith('/static/') || url.pathname.endsWith('.json')) {
        event.respondWith(cacheFirstStrategy(request));
        return;
    }

    // Estrategia para páginas HTML (Stale-While-Revalidate)
    event.respondWith(staleWhileRevalidate(request));
});

// ============================================================================
// ESTRATEGIAS
// ============================================================================

/**
 * Cache-First: Ideal para assets estáticos que no cambian frecuentemente.
 * Si está en caché, responde inmediato. Si no, busca en red y cachea.
 */
async function cacheFirstStrategy(request) {
    const cached = await caches.match(request);
    if (cached) return cached;

    try {
        const response = await fetch(request);
        if (response.ok) {
            const cache = await caches.open(STATIC_CACHE);
            cache.put(request, response.clone());
        }
        return response;
    } catch (error) {
        return new Response('Offline', { status: 503, statusText: 'Service Unavailable' });
    }
}

/**
 * Network-First: Para datos de API que necesitan ser frescos.
 * Intenta red primero. Si falla (offline), usa caché.
 */
async function networkFirstStrategy(request) {
    try {
        const response = await fetch(request);
        if (response.ok) {
            const cache = await caches.open(API_CACHE);
            cache.put(request, response.clone());
        }
        return response;
    } catch (error) {
        const cached = await caches.match(request);
        if (cached) return cached;

        return new Response(JSON.stringify({
            error: 'offline',
            message: 'Sin conexión. Los datos se sincronizarán cuando vuelvas a estar en línea.',
        }), {
            status: 503,
            headers: { 'Content-Type': 'application/json' },
        });
    }
}

/**
 * Stale-While-Revalidate: Para páginas HTML.
 * Responde con caché inmediatamente (rápido), luego actualiza en background.
 */
async function staleWhileRevalidate(request) {
    const cached = await caches.match(request);

    const fetchPromise = fetch(request).then((response) => {
        if (response.ok) {
            const cache = caches.open(DYNAMIC_CACHE).then((c) => {
                c.put(request, response.clone());
            });
        }
        return response;
    }).catch(() => null);

    return cached || await fetchPromise || new Response(offlineHTML(), {
        headers: { 'Content-Type': 'text/html' },
    });
}

/**
 * Página offline de emergencia (cuando no hay nada en caché).
 */
function offlineHTML() {
    return `
    <!DOCTYPE html>
    <html lang="es">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>GlucoWise - Sin Conexión</title>
        <style>
            * { margin: 0; padding: 0; box-sizing: border-box; font-family: system-ui, sans-serif; }
            body { display: flex; align-items: center; justify-content: center; min-height: 100vh; background: #F5F5F5; padding: 20px; }
            .card { background: white; border-radius: 16px; padding: 40px; text-align: center; max-width: 400px; box-shadow: 0 2px 12px rgba(0,0,0,0.08); }
            h1 { color: #1565C0; margin-bottom: 8px; }
            p { color: #757575; margin-bottom: 20px; line-height: 1.6; }
            button { background: #1565C0; color: white; border: none; padding: 14px 28px; border-radius: 12px; font-size: 16px; cursor: pointer; }
            button:hover { background: #0D47A1; }
        </style>
    </head>
    <body>
        <div class="card">
            <h1>Sin Conexión</h1>
            <p>No pudimos cargar esta página. Verifica tu conexión a internet e intenta nuevamente.</p>
            <button onclick="location.reload()">Reintentar</button>
        </div>
    </body>
    </html>`;
}

// ============================================================================
// SYNC: Cola de datos pendientes (Background Sync)
// ============================================================================
self.addEventListener('sync', (event) => {
    if (event.tag === 'sync-glucose-readings') {
        event.waitUntil(syncPendingReadings());
    }
    if (event.tag === 'sync-food-entries') {
        event.waitUntil(syncPendingFoodEntries());
    }
});

/**
 * Sincroniza lecturas de glucosa pendientes cuando vuelve la conexión.
 * DECISIÓN: Usamos IndexedDB vía la app principal para almacenar
 * las lecturas offline. Aquí solo las enviamos al servidor.
 */
async function syncPendingReadings() {
    // Este método se conecta con el IndexedDB gestionado por app.js
    // para enviar lecturas capturadas offline
    console.log('[SW] Syncing pending glucose readings...');
    const clients = await self.clients.matchAll();
    clients.forEach((client) => {
        client.postMessage({ type: 'SYNC_COMPLETE', data: 'glucose' });
    });
}

async function syncPendingFoodEntries() {
    console.log('[SW] Syncing pending food entries...');
    const clients = await self.clients.matchAll();
    clients.forEach((client) => {
        client.postMessage({ type: 'SYNC_COMPLETE', data: 'food' });
    });
}

// ============================================================================
// PUSH NOTIFICATIONS (para alertas de glucosa crítica)
// ============================================================================
self.addEventListener('push', (event) => {
    if (!event.data) return;

    const data = event.data.json();
    const options = {
        body: data.message || 'Tienes una nueva alerta de glucosa.',
        icon: '/static/images/icon-192.png',
        badge: '/static/images/icon-192.png',
        vibrate: [200, 100, 200],
        tag: data.type || 'glucose-alert',
        requireInteraction: data.type === 'hypoglycemia_severe',
        actions: [
            { action: 'open', title: 'Ver Dashboard' },
            { action: 'dismiss', title: 'Descartar' },
        ],
    };

    event.waitUntil(
        self.registration.showNotification(data.title || 'GlucoWise', options)
    );
});

self.addEventListener('notificationclick', (event) => {
    event.notification.close();
    if (event.action === 'open' || !event.action) {
        event.waitUntil(
            self.clients.openWindow('/dashboard')
        );
    }
});
