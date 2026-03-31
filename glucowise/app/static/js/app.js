/**
 * ============================================================================
 * GlucoWise - App.js (Inicialización Global)
 * ============================================================================
 * Registra Alpine.js stores globales, event listeners compartidos,
 * y la lógica de detección de conexión para modo offline.
 * ============================================================================
 */

document.addEventListener('alpine:init', () => {

    // ========================================================================
    // ALPINE STORE: Auth (estado global de autenticación)
    // ========================================================================
    Alpine.store('auth', {
        token: localStorage.getItem('gw_token'),
        userId: localStorage.getItem('gw_user_id'),
        role: localStorage.getItem('gw_role'),
        user: null,

        get isLoggedIn() {
            return !!this.token;
        },

        get isAdmin() {
            return this.role === 'admin';
        },

        setAuth(data) {
            this.token = data.access_token;
            this.userId = data.user_id;
            this.role = data.role;
            localStorage.setItem('gw_token', data.access_token);
            localStorage.setItem('gw_user_id', data.user_id);
            localStorage.setItem('gw_role', data.role);
        },

        clearAuth() {
            this.token = null;
            this.userId = null;
            this.role = null;
            this.user = null;
            localStorage.removeItem('gw_token');
            localStorage.removeItem('gw_user_id');
            localStorage.removeItem('gw_role');
        },

        async fetchUser() {
            if (!this.token) return null;
            const data = await GW.get('/api/auth/me');
            if (data) this.user = data;
            return data;
        },
    });

    // ========================================================================
    // ALPINE STORE: App (estado global de la app)
    // ========================================================================
    Alpine.store('app', {
        isOnline: navigator.onLine,
        isLoading: false,
        notifications: [],

        addNotification(message, type = 'info') {
            const id = Date.now();
            this.notifications.push({ id, message, type });
            setTimeout(() => {
                this.notifications = this.notifications.filter(n => n.id !== id);
            }, 5000);
        },
    });
});


// ============================================================================
// DETECCIÓN DE CONEXIÓN
// ============================================================================

window.addEventListener('online', () => {
    if (typeof Alpine !== 'undefined' && Alpine.store) {
        Alpine.store('app').isOnline = true;
        Alpine.store('app').addNotification('Conexión restaurada', 'success');
    }
    GW.showToast('Conexión restaurada', 'success');
});

window.addEventListener('offline', () => {
    if (typeof Alpine !== 'undefined' && Alpine.store) {
        Alpine.store('app').isOnline = false;
        Alpine.store('app').addNotification('Sin conexión - Modo offline activado', 'warning');
    }
    GW.showToast('Modo offline activado', 'warning');
});


// ============================================================================
// KEYBOARD SHORTCUTS
// ============================================================================

document.addEventListener('keydown', (e) => {
    // Ctrl+G → Registrar glucosa (en dashboard)
    if (e.ctrlKey && e.key === 'g') {
        e.preventDefault();
        const glucoseBtn = document.querySelector('[data-action="add-glucose"]');
        if (glucoseBtn) glucoseBtn.click();
    }

    // Ctrl+F → Registrar comida (en dashboard)
    if (e.ctrlKey && e.key === 'f' && e.shiftKey) {
        e.preventDefault();
        const foodBtn = document.querySelector('[data-action="add-food"]');
        if (foodBtn) foodBtn.click();
    }

    // Escape → Cerrar modales
    if (e.key === 'Escape') {
        document.querySelectorAll('[data-modal]').forEach(modal => {
            modal.style.display = 'none';
        });
    }
});


// ============================================================================
// ACCESIBILIDAD: Focus trap para modales
// ============================================================================

function trapFocus(element) {
    const focusable = element.querySelectorAll(
        'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])'
    );
    const firstFocusable = focusable[0];
    const lastFocusable = focusable[focusable.length - 1];

    element.addEventListener('keydown', (e) => {
        if (e.key !== 'Tab') return;

        if (e.shiftKey) {
            if (document.activeElement === firstFocusable) {
                lastFocusable.focus();
                e.preventDefault();
            }
        } else {
            if (document.activeElement === lastFocusable) {
                firstFocusable.focus();
                e.preventDefault();
            }
        }
    });
}


console.log('[GW] App.js initialized ✓');
