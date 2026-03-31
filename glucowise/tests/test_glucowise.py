"""
============================================================================
GlucoWise - Suite de Tests
============================================================================
Cubre: Seguridad, Modelos, ML Engine, API endpoints.
Ejecutar con: pytest tests/ -v
============================================================================
"""

import pytest
import json
import numpy as np
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch


# ============================================================================
# TESTS: Seguridad (Argon2, AES-256, JWT, CSRF, Keys)
# ============================================================================

class TestSecurity:
    """Tests para el módulo de seguridad core."""

    def test_password_hashing_argon2(self):
        """Verifica que Argon2id genera hashes y los valida correctamente."""
        from app.core.security import hash_password, verify_password

        password = "MiContraseña123!"
        hashed = hash_password(password)

        # El hash debe ser diferente al password original
        assert hashed != password
        # Debe contener el prefijo de Argon2id
        assert hashed.startswith("$argon2id$")
        # Verificación exitosa
        assert verify_password(password, hashed) is True
        # Verificación fallida con password incorrecto
        assert verify_password("WrongPassword", hashed) is False

    def test_password_hash_uniqueness(self):
        """Cada hash debe ser único (salt aleatorio)."""
        from app.core.security import hash_password

        hash1 = hash_password("SamePassword123")
        hash2 = hash_password("SamePassword123")
        assert hash1 != hash2  # Salt diferente cada vez

    def test_aes256_encrypt_decrypt(self):
        """Verifica encriptación AES-256-GCM roundtrip."""
        from app.core.security import encrypt_health_data, decrypt_health_data

        # Dato simple
        data = {"glucose": 120, "insulin": 5.5}
        encrypted = encrypt_health_data(data)
        decrypted = decrypt_health_data(encrypted)
        assert decrypted == data

        # String
        text = "Metformina 500mg"
        encrypted_text = encrypt_health_data(text)
        assert decrypt_health_data(encrypted_text) == text

        # Lista
        meds = ["Metformina", "Insulina Glargina"]
        encrypted_list = encrypt_health_data(meds)
        assert decrypt_health_data(encrypted_list) == meds

    def test_aes256_different_ciphertexts(self):
        """Cada encriptación debe producir ciphertext diferente (nonce único)."""
        from app.core.security import encrypt_health_data

        data = {"test": "value"}
        enc1 = encrypt_health_data(data)
        enc2 = encrypt_health_data(data)
        assert enc1 != enc2  # Nonce diferente

    def test_aes256_tamper_detection(self):
        """GCM debe detectar manipulación del ciphertext."""
        from app.core.security import encrypt_health_data, decrypt_health_data

        encrypted = encrypt_health_data({"safe": True})
        # Manipular un byte del ciphertext
        parts = encrypted.split(":")
        tampered = parts[0] + ":" + "FF" + parts[1][2:]

        with pytest.raises(Exception):
            decrypt_health_data(tampered)

    def test_jwt_create_and_decode(self):
        """Verifica creación y decodificación de JWT."""
        from app.core.security import create_access_token, decode_access_token

        token = create_access_token(user_id=42, role="user")
        payload = decode_access_token(token)

        assert payload is not None
        assert payload["sub"] == "42"
        assert payload["role"] == "user"
        assert "exp" in payload
        assert "jti" in payload  # ID único

    def test_jwt_expiration(self):
        """Token expirado debe retornar None."""
        from app.core.security import create_access_token, decode_access_token

        token = create_access_token(
            user_id=1, expires_delta=timedelta(seconds=-1)
        )
        assert decode_access_token(token) is None

    def test_jwt_invalid_token(self):
        """Token inválido debe retornar None."""
        from app.core.security import decode_access_token

        assert decode_access_token("invalid.token.here") is None
        assert decode_access_token("") is None

    def test_csrf_token_generation_and_validation(self):
        """Verifica generación y validación de tokens CSRF."""
        from app.core.security import generate_csrf_token, validate_csrf_token

        session_id = "session-abc-123"
        token = generate_csrf_token(session_id)

        assert isinstance(token, str)
        assert len(token) > 0
        # Validación exitosa
        assert validate_csrf_token(token, session_id) is True
        # Validación fallida con otra sesión
        assert validate_csrf_token(token, "wrong-session") is False

    def test_activation_key_format(self):
        """Verifica formato de keys de activación."""
        from app.core.security import generate_activation_key, generate_batch_keys

        key = generate_activation_key("PRO", 90)
        assert key.startswith("PRO-90-DAYS-")
        assert len(key.split("-")) == 4
        # Parte aleatoria es hexadecimal de 8 caracteres
        random_part = key.split("-")[-1]
        assert len(random_part) == 8
        assert all(c in "0123456789ABCDEF" for c in random_part)

    def test_batch_keys_unique(self):
        """Todos los keys en un lote deben ser únicos."""
        from app.core.security import generate_batch_keys

        keys = generate_batch_keys("PRO", 30, 100)
        assert len(keys) == 100
        assert len(set(keys)) == 100  # Todos únicos


# ============================================================================
# TESTS: ML Engine
# ============================================================================

class TestMLEngine:
    """Tests para el motor de aprendizaje automático."""

    def test_compensation_tips_generation(self):
        """Verifica generación de consejos de compensación."""
        from app.ml.engine import generate_compensation_tips

        # Alimento alto en carbs
        tips = generate_compensation_tips("Helado", carbs_g=45, glycemic_index=65)
        assert tips.food_name == "Helado"
        assert len(tips.tips) > 0
        assert any("caminar" in t.lower() for t in tips.tips)

        # Alimento alto IG
        tips_high_gi = generate_compensation_tips("Papa", carbs_g=37, glycemic_index=78)
        assert any("proteína" in t.lower() or "grasa" in t.lower() for t in tips_high_gi.tips)

    def test_compensation_tips_no_judgment(self):
        """Los consejos NO deben contener lenguaje negativo."""
        from app.ml.engine import generate_compensation_tips

        tips = generate_compensation_tips("Pastel de chocolate", carbs_g=60, glycemic_index=75)

        negative_words = ["no debes", "prohibido", "malo", "peligro", "error", "pecado"]
        for tip in tips.tips:
            for word in negative_words:
                assert word not in tip.lower(), f"Encontrado lenguaje negativo: '{word}' en '{tip}'"

    def test_hba1c_formula_nathan(self):
        """Verifica la fórmula Nathan (2008) para HbA1c."""
        from app.ml.engine import NATHAN_SLOPE, NATHAN_INTERCEPT

        # eAG = 28.7 × A1C − 46.7
        # A1C = (eAG + 46.7) / 28.7

        # HbA1c de 7% → eAG ≈ 154 mg/dL
        expected_eag = 28.7 * 7.0 - 46.7  # = 154.2
        assert abs(expected_eag - 154.2) < 0.1

        # eAG de 126 → HbA1c ≈ 6.0%
        a1c = (126 + NATHAN_INTERCEPT) / NATHAN_SLOPE
        assert abs(a1c - 6.0) < 0.1

    def test_glucose_ranges_clinical(self):
        """Verifica que los rangos de glucosa siguen estándares ADA."""
        from app.ml.engine import GLUCOSE_RANGES, POSTPRANDIAL_RANGES, SPIKE_THRESHOLD

        # Hipoglucemia severa: <54 mg/dL (ADA 2024)
        assert GLUCOSE_RANGES["hypoglycemia_severe"] == (0, 54)
        # Normal en ayunas: 70-100 mg/dL
        assert GLUCOSE_RANGES["normal"] == (70, 100)
        # Spike threshold: 180 mg/dL (post-prandial ADA)
        assert SPIKE_THRESHOLD == 180

    def test_fiber_recommendation_threshold(self):
        """El umbral de fibra debe ser 5g (guía ADA)."""
        from app.ml.engine import MIN_FIBER_RECOMMENDATION
        assert MIN_FIBER_RECOMMENDATION == 5.0


# ============================================================================
# TESTS: Modelos de Datos
# ============================================================================

class TestFoodModel:
    """Tests para el modelo Food y serialización."""

    def test_food_to_dict(self):
        """Verifica serialización a JSON."""
        from app.models.food import Food

        food = Food(
            id=1, name="Manzana", category="Frutas",
            carbs_g=25, fiber_g=4.4, fat_g=0.3, protein_g=0.5,
            glycemic_index=36, image_url=None,
            serving_description="1 mediana",
        )
        d = food.to_dict()
        assert d["nombre"] == "Manzana"
        assert d["carbs"] == 25
        assert d["fibra"] == 4.4
        assert d["IG"] == 36

    def test_food_from_dict(self):
        """Verifica deserialización desde JSON."""
        from app.models.food import Food

        data = {
            "nombre": "Lentejas",
            "categoria": "Legumbres",
            "carbs": 20,
            "fibra": 7.8,
            "grasas": 0.4,
            "proteinas": 9.0,
            "IG": 26,
        }
        food = Food.from_dict(data)
        assert food.name == "Lentejas"
        assert food.fiber_g == 7.8
        assert food.glycemic_index == 26

    def test_food_from_dict_english_keys(self):
        """from_dict debe aceptar tanto keys en español como inglés."""
        from app.models.food import Food

        data_en = {
            "name": "Broccoli",
            "category": "Vegetables",
            "carbs_g": 6,
            "fiber_g": 2.4,
            "fat_g": 0.4,
            "protein_g": 2.8,
            "glycemic_index": 15,
        }
        food = Food.from_dict(data_en)
        assert food.name == "Broccoli"
        assert food.carbs_g == 6


# ============================================================================
# TESTS: Enums de Salud
# ============================================================================

class TestHealthEnums:
    """Verifica que los enums de salud son correctos."""

    def test_diabetes_types(self):
        from app.models.health import DiabetesType
        assert DiabetesType.TYPE_1.value == "type_1"
        assert DiabetesType.GESTATIONAL.value == "gestational"
        assert DiabetesType.LADA.value == "lada"

    def test_reading_types(self):
        from app.models.health import ReadingType
        assert ReadingType.FASTING.value == "fasting"
        assert ReadingType.POST_MEAL_2H.value == "post_meal_2h"

    def test_meal_types(self):
        from app.models.health import MealType
        assert MealType.BREAKFAST.value == "breakfast"
        assert MealType.MIDNIGHT.value == "midnight"

    def test_membership_status(self):
        from app.models.user import MembershipStatus
        assert MembershipStatus.TRIAL.value == "trial"
        assert MembershipStatus.ACTIVE.value == "active"


# ============================================================================
# TESTS: Configuración
# ============================================================================

class TestConfig:
    """Verifica la configuración de la aplicación."""

    def test_aes_key_validation(self):
        """AES key debe tener exactamente 32 caracteres."""
        from pydantic import ValidationError
        from app.core.config import Settings

        # Key válida (32 chars)
        s = Settings(AES_ENCRYPTION_KEY="a" * 32)
        assert len(s.AES_ENCRYPTION_KEY) == 32

        # Key inválida (no 32 chars)
        with pytest.raises(ValidationError):
            Settings(AES_ENCRYPTION_KEY="short")

    def test_default_settings(self):
        """Valores por defecto deben ser razonables para desarrollo."""
        from app.core.config import Settings

        s = Settings()
        assert s.APP_NAME == "GlucoWise"
        assert s.DEBUG is True
        assert s.TRIAL_DAYS == 14
        assert s.JWT_ALGORITHM == "HS256"

    def test_is_production(self):
        """Propiedad is_production debe funcionar."""
        from app.core.config import Settings

        dev = Settings(APP_ENV="development")
        assert dev.is_production is False

        prod = Settings(APP_ENV="production")
        assert prod.is_production is True


# ============================================================================
# TESTS: PDF Export
# ============================================================================

class TestPDFExport:
    """Tests para la generación de PDF médico."""

    def test_pdf_generation_basic(self):
        """Verifica que se genera un PDF válido."""
        from app.services.pdf_export import generate_medical_pdf

        report_data = {
            "patient": {"name": "Test Patient", "email": "test@test.com"},
            "period_days": 30,
            "glucose_stats": {
                "average": 130.5,
                "min": 72,
                "max": 210,
                "readings_count": 45,
                "time_in_range_pct": 72.5,
                "below_range_pct": 3.2,
                "above_range_pct": 24.3,
            },
            "hba1c_estimate": {"value": 6.8, "confidence": "medium"},
            "food_trends": [
                {"name": "Arroz blanco", "avg_spike": 85.2, "spike_count": 4, "label": "avoid"},
                {"name": "Lentejas", "avg_spike": 22.1, "spike_count": 0, "label": "safe"},
            ],
            "digestive_status": {"has_issues": False, "recommendation": None},
        }

        pdf_bytes = generate_medical_pdf(report_data, "Test Patient")

        # Debe ser bytes válidos
        assert isinstance(pdf_bytes, bytes)
        assert len(pdf_bytes) > 1000  # PDF mínimo razonable
        # Debe tener header PDF
        assert pdf_bytes[:5] == b'%PDF-'

    def test_pdf_generation_empty_data(self):
        """PDF debe generarse incluso con datos mínimos."""
        from app.services.pdf_export import generate_medical_pdf

        minimal_data = {
            "patient": {},
            "period_days": 7,
            "glucose_stats": {},
            "hba1c_estimate": {},
            "food_trends": [],
            "digestive_status": {"has_issues": False},
        }

        pdf_bytes = generate_medical_pdf(minimal_data, "Unknown")
        assert pdf_bytes[:5] == b'%PDF-'


# ============================================================================
# TESTS: Utilidades JavaScript (estructura de formato)
# ============================================================================

class TestSampleFoods:
    """Verifica integridad del archivo de alimentos de ejemplo."""

    def test_sample_foods_valid_json(self):
        """El archivo JSON debe ser válido y tener la estructura correcta."""
        with open("data/sample_foods.json", "r") as f:
            foods = json.load(f)

        assert isinstance(foods, list)
        assert len(foods) >= 20  # Mínimo 20 alimentos

        # Verificar estructura de cada alimento
        required_keys = {"nombre", "carbs", "fibra", "grasas", "proteinas", "IG"}
        for food in foods:
            assert required_keys.issubset(food.keys()), f"Missing keys in: {food.get('nombre', 'unknown')}"
            assert isinstance(food["carbs"], (int, float))
            assert isinstance(food["fibra"], (int, float))
            assert food["IG"] is None or isinstance(food["IG"], int)

    def test_sample_foods_gi_ranges(self):
        """Los índices glucémicos deben estar en rango válido (0-100)."""
        with open("data/sample_foods.json", "r") as f:
            foods = json.load(f)

        for food in foods:
            if food["IG"] is not None:
                assert 0 <= food["IG"] <= 100, f"IG fuera de rango en: {food['nombre']}"

    def test_high_fiber_foods_exist(self):
        """Debe haber alimentos con fibra > 5g (para recomendaciones digestivas)."""
        with open("data/sample_foods.json", "r") as f:
            foods = json.load(f)

        high_fiber = [f for f in foods if f["fibra"] >= 5.0]
        assert len(high_fiber) >= 3, "Necesitamos al menos 3 alimentos con fibra >= 5g"
