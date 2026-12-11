from flask import Blueprint, Response, jsonify, request
from routes.auth import login_required
from services.analytics import get_notifications
from services.report_service import build_report_data, generate_csv_bytes, generate_pdf_bytes

reports_bp = Blueprint("reports", __name__)


@reports_bp.route("/api/reports", methods=["GET"])
@login_required
def get_report():
    report_type = request.args.get("type", "schedule")
    title, headers, rows = build_report_data(report_type)
    notifications = get_notifications()
    return jsonify(
        {
            "report_type": report_type,
            "title": title,
            "headers": headers,
            "rows": rows,
            "notifications": notifications,
        }
    ), 200


@reports_bp.route("/api/reports/export/csv", methods=["GET"])
@login_required
def export_csv():
    report_type = request.args.get("type", "schedule")
    filename, content = generate_csv_bytes(report_type)
    return Response(
        content,
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@reports_bp.route("/api/reports/export/pdf", methods=["GET"])
@login_required
def export_pdf():
    report_type = request.args.get("type", "schedule")
    filename, content = generate_pdf_bytes(report_type)
    return Response(
        content,
        mimetype="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )
