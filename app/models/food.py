"""
============================================================================
GlucoWise - Modelo de Alimentos (Catálogo)
============================================================================
DECISIÓN: Catálogo centralizado de alimentos gestionado por admins.
Soporta importación/exportación JSON masiva.
Estructura: {id, nombre, carbs, fibra, grasas, proteinas, IG, url_imagen}
============================================================================
"""

from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, Float, Boolean, DateTime, Text

from app.core.database import Base


class Food(Base):
    """
    Catálogo de alimentos con información nutricional.
    
    DECISIÓN: Índice Glucémico (IG) como columna obligatoria porque es
    el predictor más fuerte de respuesta glucémica post-prandial.
    La columna 'fiber_g' es clave para el algoritmo de ajuste por
    estreñimiento (filtrado de alimentos con fibra > 5g).
    """
    __tablename__ = "foods"

    id = Column(Integer, primary_key=True, index=True)
    
    # --- Identificación ---
    name = Column(String(200), nullable=False, index=True)
    category = Column(String(100), nullable=True)  # "Frutas", "Lácteos", etc.
    serving_description = Column(String(100), nullable=True)  # "1 taza (240ml)"
    
    # --- Valores Nutricionales por Porción ---
    carbs_g = Column(Float, nullable=False)
    fiber_g = Column(Float, nullable=False, default=0.0)
    fat_g = Column(Float, nullable=False, default=0.0)
    protein_g = Column(Float, nullable=False, default=0.0)
    calories = Column(Float, nullable=True)
    
    # --- Índice Glucémico ---
    # DECISIÓN: Escala 0-100 según Sydney University GI Database.
    # Bajo: <55, Medio: 55-69, Alto: ≥70
    glycemic_index = Column(Integer, nullable=True)
    
    # --- Imagen ---
    image_url = Column(String(500), nullable=True)
    
    # --- Admin ---
    is_active = Column(Boolean, default=True)
    created_by_admin = Column(Boolean, default=True)
    
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    def to_dict(self) -> dict:
        """Serialización para exportación JSON masiva."""
        return {
            "id": self.id,
            "nombre": self.name,
            "categoria": self.category,
            "porcion": self.serving_description,
            "carbs": self.carbs_g,
            "fibra": self.fiber_g,
            "grasas": self.fat_g,
            "proteinas": self.protein_g,
            "calorias": self.calories,
            "IG": self.glycemic_index,
            "url_imagen": self.image_url,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Food":
        """Deserialización desde JSON masivo (importación admin)."""
        return cls(
            name=data.get("nombre", data.get("name", "")),
            category=data.get("categoria", data.get("category")),
            serving_description=data.get("porcion", data.get("serving_description")),
            carbs_g=data.get("carbs", data.get("carbs_g", 0)),
            fiber_g=data.get("fibra", data.get("fiber_g", 0)),
            fat_g=data.get("grasas", data.get("fat_g", 0)),
            protein_g=data.get("proteinas", data.get("protein_g", 0)),
            calories=data.get("calorias", data.get("calories")),
            glycemic_index=data.get("IG", data.get("glycemic_index")),
            image_url=data.get("url_imagen", data.get("image_url")),
        )

    def __repr__(self):
        return f"<Food {self.name} (IG:{self.glycemic_index})>"
