/**
 * ============================================================================
 * GlucoWise - Utilidades JavaScript
 * ============================================================================
 * Módulo de utilidades compartidas entre todas las páginas:
 * - Cliente API con auth automática y manejo de errores
 * - Cola offline para registros sin conexión
 * - Formateadores de fechas, glucosa y nutrientes
 * - Helpers de UI (toasts, loading states)
 * ============================================================================
 */

// ============================================================================
// 1. CLIENTE API CENTRALIZADO
// ============================================================================

const GW = {
    /**
     * Base URL para API calls.
     * DECISIÓN: Relativa al origin para funcionar en cualquier dominio/puerto.
     */
    baseUrl: '',

    /**
     * Obtiene el token JWT del almacenamiento local.
     */
    getToken() {
        return localStorage.getItem('gw_token');
    },

    /**
     * Headers estándar para todas las peticiones.
     */
    getHeaders(extra = {}) {
        const headers = { 'Content-Type': 'application/json', ...extra };
        const token = this.getToken();
        if (token) headers['Authorization'] = `Bearer ${token}`;
        return headers;
    },

    /**
     * Fetch wrapper con manejo de errores, auth y retry.
     * 
     * @param {string} url - Endpoint relativo (ej: '/api/health/glucose')
     * @param {object} options - Opciones de fetch estándar
     * @param {number} retries - Intentos de retry (default 1)
     * @returns {Promise<object>} - JSON response o null en error
     */
    async fetch(url, options = {}, retries = 1) {
        const fullUrl = `${this.baseUrl}${url}`;
        const config = {
            ...options,
            headers: this.getHeaders(options.headers),
        };

        for (let attempt = 0; attempt <= retries; attempt++) {
            try {
                const res = await fetch(fullUrl, config);

                // Auth expirada → redirigir a login
                if (res.status === 401) {
                    localStorage.clear();
                    window.location.href = '/login';
                    return null;
                }

                // Forbidden
                if (res.status === 403) {
                    this.showToast('No tienes permisos para esta acción', 'error');
                    return null;
                }

                const data = await res.json();

                if (!res.ok) {
                    const msg = data.detail || data.message || 'Error desconocido';
                    if (attempt === retries) {
                        this.showToast(msg, 'error');
                    }
                    continue;
                }

                return data;

            } catch (err) {
                // Offline → encolar si es escritura
                if (!navigator.onLine && options.method && options.method !== 'GET') {
                    this.queueOfflineRequest(url, options);
                    this.showToast('Guardado offline. Se sincronizará al reconectar.', 'info');
                    return { _offline: true };
                }

                if (attempt === retries) {
                    console.error('[GW API]', err);
                    this.showToast('Error de conexión', 'error');
                }
            }
        }
        return null;
    },

    /** Shortcuts */
    async get(url) { return this.fetch(url); },
    async post(url, body) { return this.fetch(url, { method: 'POST', body: JSON.stringify(body) }); },
    async put(url, body) { return this.fetch(url, { method: 'PUT', body: JSON.stringify(body) }); },
    async patch(url, body) { return this.fetch(url, { method: 'PATCH', body: JSON.stringify(body) }); },
    async del(url) { return this.fetch(url, { method: 'DELETE' }); },
};


// ============================================================================
// 2. COLA OFFLINE
// ============================================================================

/**
 * DECISIÓN: Usamos localStorage como cola simple para requests offline.
 * Cuando vuelve la conexión, procesamos la cola en orden FIFO.
 * Para datos médicos críticos (glucosa baja), esto es vital.
 */
GW.queueOfflineRequest = function(url, options) {
    const queue = JSON.parse(localStorage.getItem('gw_offline_queue') || '[]');
    queue.push({
        url,
        method: options.method,
        body: options.body,
        timestamp: Date.now(),
    });
    localStorage.setItem('gw_offline_queue', JSON.stringify(queue));
};

GW.processOfflineQueue = async function() {
    const queue = JSON.parse(localStorage.getItem('gw_offline_queue') || '[]');
    if (queue.length === 0) return;

    console.log(`[GW] Processing ${queue.length} offline requests...`);
    const failed = [];

    for (const req of queue) {
        try {
            const res = await fetch(`${this.baseUrl}${req.url}`, {
                method: req.method,
                headers: this.getHeaders(),
                body: req.body,
            });
            if (!res.ok) failed.push(req);
        } catch {
            failed.push(req);
        }
    }

    localStorage.setItem('gw_offline_queue', JSON.stringify(failed));
    if (queue.length > failed.length) {
        this.showToast(`${queue.length - failed.length} registros sincronizados`, 'success');
    }
};

// Listener: procesar cola cuando vuelve la conexión
window.addEventListener('online', () => {
    GW.processOfflineQueue();
});


// ============================================================================
// 3. FORMATEADORES
// ============================================================================

GW.format = {
    /**
     * Formatea una fecha ISO a formato local legible.
     */
    date(isoString, options = {}) {
        if (!isoString) return '—';
        const defaults = { day: 'numeric', month: 'short', year: 'numeric' };
        return new Date(isoString).toLocaleDateString('es-MX', { ...defaults, ...options });
    },

    /**
     * Formatea hora de una fecha ISO.
     */
    time(isoString) {
        if (!isoString) return '—';
        return new Date(isoString).toLocaleTimeString('es-MX', { hour: '2-digit', minute: '2-digit' });
    },

    /**
     * Fecha relativa ("hace 5 min", "ayer").
     */
    relative(isoString) {
        if (!isoString) return '—';
        const diff = Date.now() - new Date(isoString).getTime();
        const minutes = Math.floor(diff / 60000);
        const hours = Math.floor(diff / 3600000);
        const days = Math.floor(diff / 86400000);

        if (minutes < 1) return 'ahora';
        if (minutes < 60) return `hace ${minutes} min`;
        if (hours < 24) return `hace ${hours}h`;
        if (days < 7) return `hace ${days} días`;
        return GW.format.date(isoString);
    },

    /**
     * Clasifica un valor de glucosa y retorna label + color.
     */
    glucose(value) {
        if (!value && value !== 0) return { label: '—', color: 'gray', class: 'text-gray-400' };
        if (value < 54) return { label: 'Hipoglucemia severa', color: 'red', class: 'text-red-700 bg-red-100' };
        if (value < 70) return { label: 'Baja', color: 'orange', class: 'text-orange-700 bg-orange-100' };
        if (value <= 100) return { label: 'Normal', color: 'green', class: 'text-green-700 bg-green-100' };
        if (value <= 140) return { label: 'Aceptable', color: 'green', class: 'text-green-600 bg-green-50' };
        if (value <= 180) return { label: 'Elevada', color: 'yellow', class: 'text-yellow-700 bg-yellow-100' };
        if (value <= 250) return { label: 'Alta', color: 'orange', class: 'text-orange-700 bg-orange-100' };
        return { label: 'Muy alta', color: 'red', class: 'text-red-700 bg-red-100' };
    },

    /**
     * Traduce reading_type al español.
     */
    readingType(type) {
        const map = {
            fasting: 'En ayunas',
            pre_meal: 'Antes de comer',
            post_meal_1h: '1h después',
            post_meal_2h: '2h después',
            bedtime: 'Antes de dormir',
            random: 'Aleatorio',
        };
        return map[type] || type;
    },

    /**
     * Traduce meal_type al español.
     */
    mealType(type) {
        const map = {
            breakfast: 'Desayuno',
            lunch: 'Comida',
            dinner: 'Cena',
            snack: 'Snack',
            midnight: 'Nocturno',
        };
        return map[type] || type;
    },

    /**
     * Formatea etiqueta ML de alimento.
     */
    foodLabel(label) {
        const map = {
            safe: { text: 'Seguro', class: 'bg-green-100 text-green-700' },
            caution: { text: 'Precaución', class: 'bg-yellow-100 text-yellow-700' },
            avoid: { text: 'Evitar', class: 'bg-red-100 text-red-700' },
        };
        return map[label] || { text: label || '', class: 'bg-gray-100 text-gray-500' };
    },

    /**
     * Número con separador de miles.
     */
    number(val, decimals = 0) {
        if (!val && val !== 0) return '—';
        return Number(val).toLocaleString('es-MX', {
            minimumFractionDigits: decimals,
            maximumFractionDigits: decimals,
        });
    },
};


// ============================================================================
// 4. UI HELPERS
// ============================================================================

/**
 * Muestra un toast notification temporal.
 * DECISIÓN: Toast propio en vez de librería externa para 0 dependencias.
 */
GW.showToast = function(message, type = 'info', duration = 4000) {
    // Crear contenedor si no existe
    let container = document.getElementById('gw-toast-container');
    if (!container) {
        container = document.createElement('div');
        container.id = 'gw-toast-container';
        container.style.cssText = 'position:fixed;top:16px;right:16px;z-index:9999;display:flex;flex-direction:column;gap:8px;max-width:360px;';
        document.body.appendChild(container);
    }

    const colors = {
        info: 'background:#1565C0;color:white;',
        success: 'background:#4CAF50;color:white;',
        error: 'background:#E53935;color:white;',
        warning: 'background:#FF9800;color:white;',
    };

    const toast = document.createElement('div');
    toast.style.cssText = `${colors[type] || colors.info}padding:12px 20px;border-radius:12px;font-size:14px;font-family:system-ui;box-shadow:0 4px 12px rgba(0,0,0,0.15);animation:slideIn 0.3s ease;opacity:1;transition:opacity 0.3s;`;
    toast.textContent = message;
    container.appendChild(toast);

    setTimeout(() => {
        toast.style.opacity = '0';
        setTimeout(() => toast.remove(), 300);
    }, duration);
};

/**
 * Estado de carga para un botón.
 */
GW.setLoading = function(button, loading, originalText = null) {
    if (loading) {
        button.dataset.originalText = button.textContent;
        button.textContent = 'Cargando...';
        button.disabled = true;
        button.style.opacity = '0.7';
    } else {
        button.textContent = originalText || button.dataset.originalText || 'Guardar';
        button.disabled = false;
        button.style.opacity = '1';
    }
};

/**
 * Confirmar acción destructiva.
 */
GW.confirm = function(message) {
    return window.confirm(message);
};


// ============================================================================
// 5. VALIDACIONES
// ============================================================================

GW.validate = {
    email(value) {
        return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value);
    },

    password(value) {
        if (value.length < 8) return 'Mínimo 8 caracteres';
        if (!/\d/.test(value)) return 'Debe contener al menos un número';
        return null; // null = válido
    },

    glucose(value) {
        const num = parseFloat(value);
        if (isNaN(num)) return 'Ingresa un número válido';
        if (num < 20 || num > 600) return 'Valor fuera de rango clínico (20-600 mg/dL)';
        return null;
    },

    required(value, fieldName = 'Este campo') {
        if (!value || (typeof value === 'string' && !value.trim())) {
            return `${fieldName} es requerido`;
        }
        return null;
    },
};


// ============================================================================
// 6. CHART HELPERS (Chart.js)
// ============================================================================

GW.charts = {
    /**
     * Colores de la marca para gráficas.
     */
    colors: {
        blue: '#1565C0',
        blueLight: 'rgba(21, 101, 192, 0.1)',
        green: '#4CAF50',
        greenLight: 'rgba(76, 175, 80, 0.1)',
        red: '#E53935',
        orange: '#FF9800',
        gray: '#757575',
        gridColor: '#F5F5F5',
    },

    /**
     * Configuración base para gráficas de glucosa.
     */
    glucoseChartConfig(labels, values) {
        return {
            type: 'line',
            data: {
                labels,
                datasets: [{
                    label: 'Glucosa (mg/dL)',
                    data: values,
                    borderColor: this.colors.blue,
                    backgroundColor: this.colors.blueLight,
                    fill: true,
                    tension: 0.4,
                    pointRadius: 3,
                    pointHoverRadius: 6,
                    pointBackgroundColor: this.colors.blue,
                    pointBorderColor: '#fff',
                    pointBorderWidth: 2,
                    borderWidth: 2.5,
                }],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: {
                    intersect: false,
                    mode: 'index',
                },
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        backgroundColor: '#333',
                        titleFont: { size: 13 },
                        bodyFont: { size: 12 },
                        padding: 10,
                        cornerRadius: 8,
                        callbacks: {
                            label: (ctx) => `${ctx.parsed.y} mg/dL`,
                        },
                    },
                },
                scales: {
                    y: {
                        beginAtZero: false,
                        min: 40,
                        grid: { color: this.colors.gridColor },
                        ticks: { font: { size: 11 }, color: '#999' },
                    },
                    x: {
                        grid: { display: false },
                        ticks: { font: { size: 10 }, color: '#999', maxRotation: 45 },
                    },
                },
            },
        };
    },

    /**
     * Configuración para gráfica de distribución de macros.
     */
    macroDonutConfig(carbs, protein, fat) {
        return {
            type: 'doughnut',
            data: {
                labels: ['Carbohidratos', 'Proteína', 'Grasa'],
                datasets: [{
                    data: [carbs, protein, fat],
                    backgroundColor: [this.colors.blue, this.colors.green, this.colors.orange],
                    borderWidth: 0,
                    hoverOffset: 4,
                }],
            },
            options: {
                responsive: true,
                cutout: '65%',
                plugins: {
                    legend: {
                        position: 'bottom',
                        labels: { font: { size: 12 }, padding: 16 },
                    },
                },
            },
        };
    },
};


// ============================================================================
// 7. REGISTRO DE SERVICE WORKER
// ============================================================================

if ('serviceWorker' in navigator) {
    window.addEventListener('load', async () => {
        try {
            const reg = await navigator.serviceWorker.register('/static/js/sw.js', { scope: '/' });
            console.log('[GW] Service Worker registered:', reg.scope);

            // Escuchar mensajes del SW (sync completado, etc.)
            navigator.serviceWorker.addEventListener('message', (event) => {
                if (event.data?.type === 'SYNC_COMPLETE') {
                    GW.showToast('Datos sincronizados correctamente', 'success');
                }
            });
        } catch (err) {
            console.warn('[GW] Service Worker registration failed:', err);
        }
    });
}


// ============================================================================
// 8. INICIALIZACIÓN GLOBAL
// ============================================================================

// Inyectar estilos del toast
const toastStyles = document.createElement('style');
toastStyles.textContent = '@keyframes slideIn{from{transform:translateX(100%);opacity:0}to{transform:translateX(0);opacity:1}}';
document.head.appendChild(toastStyles);

// Log de carga
console.log('[GW] GlucoWise Utils loaded ✓');

// Exportar globalmente
window.GW = GW;
