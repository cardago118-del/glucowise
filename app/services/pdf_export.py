"""
============================================================================
GlucoWise - Servicio de Generación de PDF Médico
============================================================================
Genera un reporte PDF visual con gráficas para el médico.
Usa ReportLab para crear PDFs profesionales con datos del paciente.
============================================================================
"""

import io
from datetime import datetime, timezone

from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.lib.colors import HexColor
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
    PageBreak, HRFlowable,
)
from reportlab.lib.enums import TA_CENTER, TA_LEFT


# Colores de la marca
BLUE = HexColor("#1565C0")
LIGHT_BLUE = HexColor("#E3F2FD")
GREEN = HexColor("#4CAF50")
RED = HexColor("#E53935")
GRAY = HexColor("#757575")
WHITE = HexColor("#FFFFFF")


def generate_medical_pdf(report_data: dict, patient_name: str) -> bytes:
    """
    Genera un PDF profesional con el reporte médico.
    
    DECISIÓN: Usamos Platypus (ReportLab) para layout automático
    con soporte de tablas, párrafos y saltos de página.
    Las gráficas se generarían con Chart.js en el frontend;
    aquí incluimos tablas de datos y métricas.
    """
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        topMargin=0.75 * inch,
        bottomMargin=0.75 * inch,
        leftMargin=0.75 * inch,
        rightMargin=0.75 * inch,
    )

    styles = getSampleStyleSheet()

    # Estilos personalizados
    title_style = ParagraphStyle(
        "GWTitle",
        parent=styles["Title"],
        fontSize=22,
        textColor=BLUE,
        spaceAfter=6,
    )
    subtitle_style = ParagraphStyle(
        "GWSubtitle",
        parent=styles["Normal"],
        fontSize=11,
        textColor=GRAY,
        spaceAfter=20,
    )
    heading_style = ParagraphStyle(
        "GWHeading",
        parent=styles["Heading2"],
        fontSize=14,
        textColor=BLUE,
        spaceBefore=16,
        spaceAfter=8,
    )
    body_style = ParagraphStyle(
        "GWBody",
        parent=styles["Normal"],
        fontSize=10,
        leading=14,
    )
    metric_style = ParagraphStyle(
        "GWMetric",
        parent=styles["Normal"],
        fontSize=18,
        textColor=BLUE,
        alignment=TA_CENTER,
    )

    story = []

    # === HEADER ===
    story.append(Paragraph("GlucoWise", title_style))
    story.append(Paragraph("Reporte Médico del Paciente", subtitle_style))
    story.append(HRFlowable(width="100%", color=BLUE, thickness=2))
    story.append(Spacer(1, 12))

    # Info del paciente
    patient = report_data.get("patient", {})
    gen_date = datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC")
    period = report_data.get("period_days", 30)

    info_data = [
        ["Paciente:", patient_name or patient.get("name", "—")],
        ["Email:", patient.get("email", "—")],
        ["Período:", f"Últimos {period} días"],
        ["Generado:", gen_date],
    ]
    info_table = Table(info_data, colWidths=[1.5 * inch, 4 * inch])
    info_table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 10),
        ("TEXTCOLOR", (0, 0), (0, -1), GRAY),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(info_table)
    story.append(Spacer(1, 20))

    # === MÉTRICAS PRINCIPALES ===
    story.append(Paragraph("Resumen de Glucosa", heading_style))

    stats = report_data.get("glucose_stats", {})
    hba1c = report_data.get("hba1c_estimate", {})

    metrics_data = [
        ["Promedio", "Mínimo", "Máximo", "Lecturas", "HbA1c Est."],
        [
            f"{stats.get('average', '—')} mg/dL",
            f"{stats.get('min', '—')} mg/dL",
            f"{stats.get('max', '—')} mg/dL",
            str(stats.get("readings_count", 0)),
            f"{hba1c.get('value', '—')}%",
        ],
    ]
    metrics_table = Table(metrics_data, colWidths=[1.2 * inch] * 5)
    metrics_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), BLUE),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 10),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("GRID", (0, 0), (-1, -1), 0.5, GRAY),
        ("BACKGROUND", (0, 1), (-1, -1), LIGHT_BLUE),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(metrics_table)
    story.append(Spacer(1, 12))

    # Time in Range
    tir = stats.get("time_in_range_pct", 0)
    below = stats.get("below_range_pct", 0)
    above = stats.get("above_range_pct", 0)

    tir_data = [
        ["Tiempo en Rango (70-180)", "Por debajo (<70)", "Por encima (>180)"],
        [f"{tir}%", f"{below}%", f"{above}%"],
    ]
    tir_table = Table(tir_data, colWidths=[2 * inch] * 3)
    tir_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), GREEN),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 10),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("GRID", (0, 0), (-1, -1), 0.5, GRAY),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(tir_table)
    story.append(Spacer(1, 20))

    # === ALIMENTOS ETIQUETADOS ===
    story.append(Paragraph("Análisis de Alimentos", heading_style))

    trends = report_data.get("food_trends", [])
    if trends:
        food_header = ["Alimento", "Prom. Pico", "Picos >180", "Etiqueta"]
        food_rows = [food_header]
        for t in trends[:15]:
            food_rows.append([
                t.get("name", "—"),
                f"+{t.get('avg_spike', 0):.0f} mg/dL",
                str(t.get("spike_count", 0)),
                t.get("label", "—").upper(),
            ])

        food_table = Table(food_rows, colWidths=[2.2 * inch, 1.2 * inch, 1.2 * inch, 1.2 * inch])
        food_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), BLUE),
            ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("GRID", (0, 0), (-1, -1), 0.5, GRAY),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, LIGHT_BLUE]),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
        ]))
        story.append(food_table)
    else:
        story.append(Paragraph(
            "No hay suficientes datos de alimentos para el análisis.",
            body_style,
        ))

    story.append(Spacer(1, 20))

    # === ESTADO DIGESTIVO ===
    digestive = report_data.get("digestive_status", {})
    if digestive.get("has_issues"):
        story.append(Paragraph("Estado Digestivo", heading_style))
        story.append(Paragraph(
            digestive.get("recommendation", "Sin recomendaciones."),
            body_style,
        ))
        story.append(Spacer(1, 12))

    # === DISCLAIMER ===
    story.append(Spacer(1, 30))
    story.append(HRFlowable(width="100%", color=GRAY, thickness=0.5))
    story.append(Spacer(1, 6))
    disclaimer_style = ParagraphStyle(
        "Disclaimer",
        parent=styles["Normal"],
        fontSize=8,
        textColor=GRAY,
        leading=10,
    )
    story.append(Paragraph(
        "AVISO: Este reporte es generado por GlucoWise con fines informativos. "
        "Las estimaciones de HbA1c son proyecciones basadas en datos autoreportados "
        "y NO sustituyen análisis de laboratorio. Consulte a su médico para "
        "decisiones clínicas. Los datos han sido procesados conforme a estándares "
        "de privacidad AES-256.",
        disclaimer_style,
    ))

    # Build PDF
    doc.build(story)
    buffer.seek(0)
    return buffer.read()
