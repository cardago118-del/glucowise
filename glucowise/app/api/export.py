"""
GlucoWise - Ruta de Exportación PDF
"""

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
import io

from app.core.database import get_db
from app.api.auth import get_current_user
from app.models.user import User
from app.ml.engine import generate_medical_report_data
from app.services.pdf_export import generate_medical_pdf

router = APIRouter(prefix="/api/export", tags=["export"])


@router.get("/pdf")
async def export_medical_pdf(
    days: int = Query(30, ge=7, le=365),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Genera y descarga el PDF del reporte médico."""
    report_data = await generate_medical_report_data(db, user.id, days)
    report_data["patient"] = {
        "name": user.full_name,
        "email": user.email,
    }

    pdf_bytes = generate_medical_pdf(report_data, user.full_name)

    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"attachment; filename=glucowise_reporte_{user.id}.pdf"
        },
    )
