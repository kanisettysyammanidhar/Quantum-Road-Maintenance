"""
Report generation service supporting JSON previews, CSV exports, and PDF exports.
"""

import csv
import io
import os
from datetime import datetime
from typing import Dict, List, Tuple

from reportlab.lib import colors
from reportlab.lib.pagesizes import landscape, A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from config import Config
from database.models import OptimizationRun, Road, Schedule, Traffic


REPORT_TITLES = {
    "schedule": "Road Maintenance Schedule Report",
    "condition": "Road Condition Assessment Report",
    "traffic": "Traffic Disruption Analysis Report (Simulated Data)",
    "cost": "Maintenance Cost & Budget Report",
    "comparison": "Classical vs Quantum QAOA Comparison Report",
    "completed": "Completed Maintenance Report",
}


def build_report_data(report_type: str) -> Tuple[str, List[str], List[List[str]]]:
    """Return (title, headers, rows) for the requested report type."""
    rtype = (report_type or "schedule").lower().strip()
    title = REPORT_TITLES.get(rtype, REPORT_TITLES["schedule"])

    if rtype == "condition":
        headers = [
            "Road ID",
            "Road Name",
            "Location",
            "Area",
            "Condition",
            "Priority",
            "Emergency Route",
            "Status",
        ]
        rows = [
            [
                str(r.road_id),
                r.road_name,
                r.location,
                r.area,
                r.road_condition,
                r.priority,
                "Yes" if r.emergency_route else "No",
                r.maintenance_status,
            ]
            for r in Road.query.order_by(Road.road_id.asc()).all()
        ]
        return title, headers, rows

    if rtype == "traffic":
        headers = [
            "Road ID",
            "Road Name",
            "Traffic Level",
            "Est. Disruption",
            "Time Period",
            "Alternative Route",
            "Data Source",
        ]
        rows = [
            [
                str(t.road_id),
                t.road.road_name if t.road else f"Road #{t.road_id}",
                t.traffic_level,
                f"{t.estimated_disruption:.1f}",
                t.time_period,
                t.alternative_route or "N/A",
                t.data_source,
            ]
            for t in Traffic.query.order_by(Traffic.estimated_disruption.desc()).all()
        ]
        return title, headers, rows

    if rtype == "cost":
        headers = [
            "Road ID",
            "Road Name",
            "Priority",
            "Condition",
            "Duration (hrs)",
            "Estimated Cost (INR)",
            "Status",
        ]
        roads = Road.query.order_by(Road.repair_cost.desc()).all()
        rows = [
            [
                str(r.road_id),
                r.road_name,
                r.priority,
                r.road_condition,
                str(r.repair_duration),
                f"{r.repair_cost:,.2f}",
                r.maintenance_status,
            ]
            for r in roads
        ]
        total_cost = sum(float(r.repair_cost) for r in roads)
        rows.append(["", "TOTAL", "", "", "", f"{total_cost:,.2f}", ""])
        return title, headers, rows

    if rtype == "comparison":
        headers = [
            "Run ID",
            "Algorithm",
            "Objective Score",
            "Total Cost (INR)",
            "Total Disruption",
            "Priority Penalty",
            "Conflicts",
            "Violations",
            "Exec Time (s)",
            "Feasibility",
        ]
        runs = OptimizationRun.query.order_by(OptimizationRun.created_at.desc()).limit(20).all()
        rows = [
            [
                str(run.run_id),
                run.algorithm,
                f"{run.objective_score:.2f}",
                f"{run.total_cost:,.2f}",
                f"{run.total_disruption:.2f}",
                f"{run.priority_penalty:.2f}",
                str(run.conflict_count),
                str(run.constraint_violations),
                f"{run.execution_time:.4f}",
                run.feasibility_status,
            ]
            for run in runs
        ]
        return title, headers, rows

    if rtype == "completed":
        headers = [
            "Road ID",
            "Road Name",
            "Location",
            "Priority",
            "Repair Cost (INR)",
            "Duration (hrs)",
            "Assigned Team",
            "Status",
        ]
        roads = Road.query.filter_by(maintenance_status="Completed").all()
        rows = [
            [
                str(r.road_id),
                r.road_name,
                r.location,
                r.priority,
                f"{r.repair_cost:,.2f}",
                str(r.repair_duration),
                r.preferred_team or "Unassigned",
                r.maintenance_status,
            ]
            for r in roads
        ]
        return title, headers, rows

    # Default: schedule report
    headers = [
        "Schedule ID",
        "Road Name",
        "Priority",
        "Date",
        "Time Window",
        "Assigned Team",
        "Est. Cost (INR)",
        "Disruption",
        "Method",
        "Status",
    ]
    schedules = Schedule.query.order_by(Schedule.maintenance_date.asc(), Schedule.start_time.asc()).all()
    rows = [
        [
            str(s.schedule_id),
            s.road.road_name if s.road else f"Road #{s.road_id}",
            s.road.priority if s.road else "-",
            s.maintenance_date,
            f"{s.start_time}-{s.end_time}",
            s.team.team_name if s.team else "Unassigned",
            f"{s.estimated_cost:,.2f}",
            f"{s.expected_disruption:.2f}",
            s.optimization_method,
            s.schedule_status,
        ]
        for s in schedules
    ]
    return title, headers, rows


def generate_csv_bytes(report_type: str) -> Tuple[str, bytes]:
    """Generate CSV export bytes and filename."""
    title, headers, rows = build_report_data(report_type)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([title])
    writer.writerow([f"Generated At: {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}"])
    writer.writerow(["Note: Traffic and road inputs are simulated academic sample data."])
    writer.writerow([])
    writer.writerow(headers)
    writer.writerows(rows)

    filename = f"{report_type}_report_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.csv"
    return filename, output.getvalue().encode("utf-8")


def generate_pdf_bytes(report_type: str) -> Tuple[str, bytes]:
    """Generate PDF report bytes using ReportLab."""
    title, headers, rows = build_report_data(report_type)
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=24,
        rightMargin=24,
        topMargin=24,
        bottomMargin=24,
    )
    styles = getSampleStyleSheet()
    elements = []

    elements.append(Paragraph(f"<b>{title}</b>", styles["Title"]))
    elements.append(
        Paragraph(
            f"Generated: {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')} | "
            "Quantum-Based Intelligent Road Maintenance System (UC-057) | "
            "<i>Simulated Academic Dataset</i>",
            styles["Normal"],
        )
    )
    elements.append(Spacer(1, 14))

    if not rows:
        elements.append(Paragraph("No records available for this report.", styles["Normal"]))
    else:
        table_data = [headers] + rows
        table = Table(table_data, repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, 0), 8),
                    ("FONTSIZE", (0, 1), (-1, -1), 8),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        elements.append(table)

    doc.build(elements)
    filename = f"{report_type}_report_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.pdf"

    os.makedirs(Config.REPORTS_DIR, exist_ok=True)
    pdf_bytes = buffer.getvalue()
    return filename, pdf_bytes
