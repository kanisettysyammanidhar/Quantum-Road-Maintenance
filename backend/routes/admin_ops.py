"""
Admin Complaint Workflow, 4-Layer Map Dashboard, Database Management,
Backup & Restore, and Audit/Security Log APIs.
"""

import csv
import io
import os
import shutil
import sqlite3
from datetime import datetime, timezone

from flask import Blueprint, Response, current_app, jsonify, request, send_from_directory, session
from sqlalchemy import text

from config import Config
from database.db import db
from database.models import (
    Admin,
    AdminAuditLog,
    BackupLog,
    CitizenReport,
    LocationSharingSession,
    Maintenance,
    MaintenanceTeam,
    Notification,
    OptimizationRun,
    ReportUpdate,
    Road,
    Schedule,
    SecurityLog,
    Traffic,
    User,
)
from routes.auth import login_required
from routes.maps_location import _expire_stale_sessions
from services.analytics import get_dashboard_stats
from services.security import log_admin_audit, sanitize_text

admin_ops_bp = Blueprint("admin_ops", __name__)

VALID_PRIORITIES = {"Low", "Medium", "High", "Emergency"}


def _sqlite_db_path() -> str:
    uri = current_app.config.get("SQLALCHEMY_DATABASE_URI") or Config.SQLALCHEMY_DATABASE_URI
    if uri.startswith("sqlite:///"):
        return os.path.abspath(uri.replace("sqlite:///", "", 1))
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "quantum_road_maintenance.db"))


@admin_ops_bp.route("/api/admin/dashboard", methods=["GET"])
@login_required
def admin_dashboard_summary():
    _expire_stale_sessions()
    stats = get_dashboard_stats()
    reports = CitizenReport.query.filter_by(is_archived=False).all()
    active_sharing = LocationSharingSession.query.filter_by(sharing_status="Active").count()
    return jsonify(
        {
            "road_stats": stats,
            "complaint_stats": {
                "total": len(reports),
                "pending": sum(1 for r in reports if r.status in ("Pending", "Submitted")),
                "under_review": sum(1 for r in reports if r.status == "Under Review"),
                "verified": sum(1 for r in reports if r.status == "Verified"),
                "scheduled": sum(1 for r in reports if r.status in ("Scheduled", "In Progress")),
                "completed": sum(1 for r in reports if r.status == "Completed"),
                "rejected": sum(1 for r in reports if r.status == "Rejected"),
                "emergency": sum(1 for r in reports if r.priority == "Emergency"),
            },
            "active_live_location_sessions": active_sharing,
        }
    ), 200


# -------------------- ADMIN COMPLAINT MANAGEMENT --------------------

@admin_ops_bp.route("/api/admin/reports", methods=["GET"])
@login_required
def admin_list_reports():
    status = (request.args.get("status") or "").strip()
    priority = (request.args.get("priority") or "").strip()
    search = (request.args.get("search") or "").strip()

    query = CitizenReport.query.filter_by(is_archived=False)
    if status:
        query = query.filter(CitizenReport.status == status)
    if priority:
        query = query.filter(CitizenReport.priority == priority)
    if search:
        like = f"%{search}%"
        query = query.filter(
            db.or_(
                CitizenReport.complaint_id.ilike(like),
                CitizenReport.road_name.ilike(like),
                CitizenReport.title.ilike(like),
                CitizenReport.location_name.ilike(like),
                CitizenReport.area.ilike(like),
                CitizenReport.district.ilike(like),
                CitizenReport.address.ilike(like),
            )
        )

    reports = query.order_by(CitizenReport.created_at.desc()).all()
    return jsonify({"reports": [r.to_dict(include_details=True) for r in reports]}), 200


@admin_ops_bp.route("/api/admin/reports/<int:report_id>", methods=["GET"])
@login_required
def admin_get_report(report_id):
    rep = db.session.get(CitizenReport, report_id)
    if not rep:
        return jsonify({"error": "Complaint not found."}), 404
    return jsonify({"report": rep.to_dict(include_details=True)}), 200


@admin_ops_bp.route("/api/admin/reports/<int:report_id>/verify", methods=["PUT"])
@login_required
def admin_verify_report(report_id):
    """
    Verify a citizen complaint and convert it into a Pending maintenance job (Road)
    for Quantum QAOA / Classical optimization, preventing duplicate maintenance jobs.
    """
    rep = db.session.get(CitizenReport, report_id)
    if not rep or rep.is_archived:
        return jsonify({"error": "Complaint not found."}), 404
    if rep.is_duplicate_of:
        return jsonify({"error": f"Complaint is marked as duplicate of Report #{rep.is_duplicate_of}."}), 400

    data = request.get_json(silent=True) or {}
    priority = data.get("priority") or rep.priority
    if priority not in VALID_PRIORITIES:
        return jsonify({"error": "Priority must be Low, Medium, High, or Emergency."}), 400

    remarks = sanitize_text(data.get("admin_remarks") or data.get("remarks") or "Verified by authority.", 500)
    team_id = data.get("assigned_team_id")
    convert_to_job = bool(data.get("convert_to_job", True))

    rep.priority = priority
    rep.admin_notes = remarks
    rep.status = "Verified"

    team_name = "Team Alpha"
    if team_id:
        team = db.session.get(MaintenanceTeam, int(team_id))
        if team:
            rep.assigned_team_id = team.team_id
            team_name = team.team_name

    created_road = None
    if convert_to_job:
        if rep.road_id:
            existing_road = db.session.get(Road, rep.road_id)
            if existing_road:
                existing_road.priority = priority
                if team_id:
                    existing_road.preferred_team = team_name
                created_road = existing_road.to_dict()
        if not created_road:
            cond_map = {"Low": "Moderate", "Medium": "Poor", "High": "Poor", "Emergency": "Critical"}
            new_road = Road(
                road_name=(rep.road_name or rep.title)[:140],
                location=rep.location_name,
                area=rep.area,
                road_condition=cond_map.get(priority, "Poor"),
                traffic_level=data.get("traffic_level") or ("High" if priority in ("High", "Emergency") else "Medium"),
                priority=priority,
                repair_cost=float(data.get("repair_cost", 68000)),
                repair_duration=int(data.get("repair_duration", 4)),
                preferred_team=team_name,
                emergency_route=(priority == "Emergency"),
                maintenance_status="Pending",
                latitude=rep.latitude,
                longitude=rep.longitude,
            )
            db.session.add(new_road)
            db.session.flush()
            db.session.add(
                Traffic(
                    road_id=new_road.road_id,
                    traffic_level=new_road.traffic_level,
                    estimated_disruption=85.0 if new_road.traffic_level == "High" else 55.0,
                    time_period="Peak Morning (08:00-12:00)",
                    alternative_route=f"Alternate detour near {new_road.area}",
                    data_source="Verified Citizen Complaint",
                )
            )
            rep.road_id = new_road.road_id
            created_road = new_road.to_dict()

    db.session.add(
        ReportUpdate(
            report_id=rep.report_id,
            status="Verified",
            remarks=remarks,
            updated_by=session.get("username", "syam"),
        )
    )
    db.session.add(
        Notification(
            user_id=rep.user_id,
            report_id=rep.report_id,
            target_role="CITIZEN",
            title=f"Complaint {rep.complaint_id} Verified",
            message=f"Your complaint on {rep.road_name or rep.location_name} has been verified ({priority} priority) and queued for optimization.",
        )
    )
    if rep.assigned_team_id:
        db.session.add(
            Notification(
                team_id=rep.assigned_team_id,
                report_id=rep.report_id,
                target_role="MAINTENANCE_TEAM",
                title=f"New Job Assigned: {rep.complaint_id}",
                message=f"Assigned {rep.road_name or rep.location_name} ({priority} priority) at {rep.location_name}.",
            )
        )

    db.session.commit()
    log_admin_audit(
        session.get("admin_id"),
        "VERIFY_COMPLAINT",
        "citizen_reports",
        rep.report_id,
        f"Verified {rep.complaint_id} (priority={priority}, road_id={rep.road_id}).",
    )
    return jsonify(
        {
            "message": f"Complaint {rep.complaint_id} verified and queued for optimization.",
            "report": rep.to_dict(include_details=True),
            "road": created_road,
        }
    ), 200


@admin_ops_bp.route("/api/admin/reports/<int:report_id>/reject", methods=["PUT"])
@login_required
def admin_reject_report(report_id):
    rep = db.session.get(CitizenReport, report_id)
    if not rep or rep.is_archived:
        return jsonify({"error": "Complaint not found."}), 404

    data = request.get_json(silent=True) or {}
    reason = sanitize_text(data.get("reason") or data.get("admin_remarks") or "", 500)
    if not reason:
        return jsonify({"error": "A rejection reason is required."}), 400

    rep.status = "Rejected"
    rep.admin_notes = reason
    db.session.add(
        ReportUpdate(
            report_id=rep.report_id,
            status="Rejected",
            remarks=reason,
            updated_by=session.get("username", "syam"),
        )
    )
    db.session.add(
        Notification(
            user_id=rep.user_id,
            report_id=rep.report_id,
            target_role="CITIZEN",
            title=f"Complaint {rep.complaint_id} Rejected",
            message=f"Your complaint on {rep.road_name or rep.location_name} was rejected. Reason: {reason}",
        )
    )
    db.session.commit()
    log_admin_audit(
        session.get("admin_id"),
        "REJECT_COMPLAINT",
        "citizen_reports",
        rep.report_id,
        f"Rejected {rep.complaint_id}: {reason}",
    )
    return jsonify({"message": f"Complaint {rep.complaint_id} rejected.", "report": rep.to_dict(include_details=True)}), 200


@admin_ops_bp.route("/api/admin/reports/<int:report_id>/priority", methods=["PUT"])
@login_required
def admin_update_report_priority(report_id):
    rep = db.session.get(CitizenReport, report_id)
    if not rep or rep.is_archived:
        return jsonify({"error": "Complaint not found."}), 404

    data = request.get_json(silent=True) or {}
    if "priority" in data:
        if data["priority"] not in VALID_PRIORITIES:
            return jsonify({"error": "Invalid priority."}), 400
        rep.priority = data["priority"]
    if "admin_remarks" in data or "admin_notes" in data:
        rep.admin_notes = sanitize_text(data.get("admin_remarks") or data.get("admin_notes") or "", 500)
    if "assigned_team_id" in data:
        tid = data["assigned_team_id"]
        if tid in (None, "", 0, "0"):
            rep.assigned_team_id = None
        else:
            team = db.session.get(MaintenanceTeam, int(tid))
            if not team:
                return jsonify({"error": "Selected team not found."}), 404
            rep.assigned_team_id = team.team_id
            db.session.add(
                Notification(
                    team_id=team.team_id,
                    report_id=rep.report_id,
                    target_role="MAINTENANCE_TEAM",
                    title=f"Job Assigned: {rep.complaint_id}",
                    message=f"{rep.road_name or rep.location_name} ({rep.priority} priority) assigned to {team.team_name}.",
                )
            )
    if "duplicate_of_id" in data and data["duplicate_of_id"]:
        rep.is_duplicate_of = int(data["duplicate_of_id"])
        rep.status = "Rejected"
        rep.admin_notes = f"Marked duplicate of Complaint #{rep.is_duplicate_of}."

    db.session.add(
        ReportUpdate(
            report_id=rep.report_id,
            status=rep.status,
            remarks=rep.admin_notes or f"Priority updated to {rep.priority}.",
            updated_by=session.get("username", "syam"),
        )
    )
    db.session.commit()
    log_admin_audit(
        session.get("admin_id"),
        "UPDATE_COMPLAINT_PRIORITY",
        "citizen_reports",
        rep.report_id,
        f"Updated {rep.complaint_id} priority={rep.priority}, team={rep.assigned_team_id}.",
    )
    return jsonify({"message": "Complaint details updated.", "report": rep.to_dict(include_details=True)}), 200


# -------------------- 4-LAYER ADMIN MAP DASHBOARD --------------------

@admin_ops_bp.route("/api/admin/map/complaints", methods=["GET"])
@login_required
def admin_map_layers():
    """Return 4 distinct map layers for the Admin Map Dashboard."""
    _expire_stale_sessions()
    status = (request.args.get("status") or "").strip()
    priority = (request.args.get("priority") or "").strip()
    search = (request.args.get("search") or "").strip()

    q = CitizenReport.query.filter_by(is_archived=False)
    if status:
        q = q.filter(CitizenReport.status == status)
    if priority:
        q = q.filter(CitizenReport.priority == priority)
    if search:
        like = f"%{search}%"
        q = q.filter(
            db.or_(
                CitizenReport.complaint_id.ilike(like),
                CitizenReport.road_name.ilike(like),
                CitizenReport.title.ilike(like),
                CitizenReport.location_name.ilike(like),
                CitizenReport.area.ilike(like),
                CitizenReport.district.ilike(like),
                CitizenReport.address.ilike(like),
            )
        )

    complaints = [r.to_dict(include_details=True) for r in q.order_by(CitizenReport.created_at.desc()).all()]
    roads = [r.to_dict() for r in Road.query.filter_by(is_archived=False).all()]
    scheduled_roads = [r for r in roads if r["maintenance_status"] in ("Scheduled", "In Progress")]
    completed_roads = [r for r in roads if r["maintenance_status"] == "Completed"]
    damaged_roads = [r for r in roads if r["maintenance_status"] == "Pending"]

    active_live = [
        s.to_dict()
        for s in LocationSharingSession.query.filter_by(sharing_status="Active", consent_status=True)
        .order_by(LocationSharingSession.last_updated_at.desc())
        .all()
    ]

    return jsonify(
        {
            "complaints": complaints,
            "layers": {
                "damaged_roads": damaged_roads,
                "citizen_live_locations": active_live,
                "scheduled_maintenance": scheduled_roads,
                "completed_maintenance": completed_roads,
            },
        }
    ), 200


# -------------------- ADMIN-CONTROLLED DATABASE MANAGEMENT & BACKUP --------------------

DB_SECTIONS = {
    "users": ("Citizen Database", User, "user_id"),
    "citizen_reports": ("Complaint Database", CitizenReport, "report_id"),
    "roads": ("Road Database", Road, "road_id"),
    "maintenance": ("Maintenance Database", Maintenance, "maintenance_id"),
    "maintenance_teams": ("Team Database", MaintenanceTeam, "team_id"),
    "schedules": ("Schedule Database", Schedule, "schedule_id"),
    "optimization_runs": ("Optimization Database", OptimizationRun, "run_id"),
    "notifications": ("Notification Database", Notification, "notification_id"),
    "security_logs": ("Security Audit Database", SecurityLog, "log_id"),
}


@admin_ops_bp.route("/api/admin/database/overview", methods=["GET"])
@login_required
def admin_database_overview():
    db_path = _sqlite_db_path()
    db_size = os.path.getsize(db_path) if os.path.exists(db_path) else 0
    integrity_res = db.session.execute(text("PRAGMA integrity_check")).scalar()
    latest_backup = BackupLog.query.order_by(BackupLog.created_at.desc()).first()

    counts = {key: model.query.count() for key, (_, model, _) in DB_SECTIONS.items()}
    counts["admin_audit_logs"] = AdminAuditLog.query.count()

    return jsonify(
        {
            "health": "Healthy" if str(integrity_res).lower() == "ok" else str(integrity_res),
            "db_size_bytes": db_size,
            "counts": counts,
            "sections": [{"key": k, "label": label, "count": counts[k]} for k, (label, _, _) in DB_SECTIONS.items()],
            "latest_backup": latest_backup.to_dict() if latest_backup else None,
        }
    ), 200


@admin_ops_bp.route("/api/admin/database/records", methods=["GET"])
@login_required
def admin_database_records():
    table_key = (request.args.get("table") or "citizen_reports").strip()
    search = (request.args.get("search") or "").strip().lower()
    include_archived = str(request.args.get("include_archived", "false")).lower() == "true"

    if table_key not in DB_SECTIONS:
        return jsonify({"error": "Invalid database section requested."}), 400

    label, model, pk_attr = DB_SECTIONS[table_key]
    query = model.query
    if hasattr(model, "is_archived") and not include_archived:
        query = query.filter(model.is_archived == False)

    rows = query.order_by(getattr(model, pk_attr).desc()).limit(200).all()
    records = []
    for row in rows:
        d = row.to_dict()
        # Never expose sensitive hashes or internal secrets
        d.pop("password_hash", None)
        d.pop("reset_token_hash", None)
        if search:
            blob = " ".join(str(v) for v in d.values()).lower()
            if search not in blob:
                continue
        records.append(d)

    return jsonify({"table": table_key, "label": label, "records": records, "count": len(records)}), 200


@admin_ops_bp.route("/api/admin/database/records/<table_key>/<int:record_id>", methods=["PUT"])
@login_required
def admin_database_edit_record(table_key, record_id):
    """Controlled administrative record edit requiring re-authentication password & audit logging."""
    data = request.get_json(silent=True) or {}
    admin_password = data.get("admin_password") or ""
    admin = db.session.get(Admin, session["admin_id"])
    if not admin or not admin.check_password(admin_password):
        return jsonify({"error": "Administrator password re-verification is required for database edits."}), 403

    if table_key not in ("roads", "users", "citizen_reports", "maintenance_teams"):
        return jsonify({"error": "Direct editing is restricted for this table."}), 400

    _, model, _ = DB_SECTIONS[table_key]
    rec = db.session.get(model, record_id)
    if not rec:
        return jsonify({"error": "Record not found."}), 404

    updates = data.get("fields") or {}
    changed_keys = []
    if table_key == "roads":
        for k in ("road_name", "location", "area", "road_condition", "traffic_level", "priority", "maintenance_status"):
            if k in updates:
                setattr(rec, k, sanitize_text(updates[k], 150))
                changed_keys.append(k)
    elif table_key == "users":
        for k in ("full_name", "phone", "address"):
            if k in updates:
                setattr(rec, k, sanitize_text(updates[k], 250))
                changed_keys.append(k)
        if "is_active" in updates:
            rec.is_active = bool(updates["is_active"])
            rec.account_status = "Active" if rec.is_active else "Suspended"
            changed_keys.append("is_active")
    elif table_key == "citizen_reports":
        for k in ("priority", "status", "admin_notes"):
            if k in updates:
                setattr(rec, k, sanitize_text(updates[k], 500))
                changed_keys.append(k)
    elif table_key == "maintenance_teams":
        for k in ("availability_status", "specialization"):
            if k in updates:
                setattr(rec, k, sanitize_text(updates[k], 150))
                changed_keys.append(k)

    db.session.commit()
    log_admin_audit(
        admin.admin_id,
        "DB_EDIT_RECORD",
        table_key,
        record_id,
        f"Edited fields {changed_keys} in {table_key}#{record_id}.",
    )
    return jsonify({"message": "Record updated and logged in audit trail.", "record": rec.to_dict()}), 200


@admin_ops_bp.route("/api/admin/database/records/<table_key>/<int:record_id>/archive", methods=["POST"])
@login_required
def admin_database_archive_record(table_key, record_id):
    """Soft-archive important records instead of immediate destructive deletion."""
    if table_key not in DB_SECTIONS:
        return jsonify({"error": "Invalid table."}), 400
    _, model, _ = DB_SECTIONS[table_key]
    rec = db.session.get(model, record_id)
    if not rec:
        return jsonify({"error": "Record not found."}), 404

    data = request.get_json(silent=True) or {}
    archive_state = bool(data.get("archive", True))

    if hasattr(rec, "is_archived"):
        rec.is_archived = archive_state
        action = "ARCHIVE_RECORD" if archive_state else "RESTORE_ARCHIVED_RECORD"
    elif table_key == "users":
        rec.is_active = not archive_state
        rec.account_status = "Archived" if archive_state else "Active"
        action = "ARCHIVE_CITIZEN" if archive_state else "ACTIVATE_CITIZEN"
    else:
        return jsonify({"error": "This audit/log table cannot be archived or deleted."}), 400

    db.session.commit()
    log_admin_audit(
        session.get("admin_id"),
        action,
        table_key,
        record_id,
        f"{action} on {table_key}#{record_id}.",
    )
    return jsonify({"message": f"Record #{record_id} updated ({action})."}), 200


@admin_ops_bp.route("/api/admin/database/export", methods=["GET"])
@login_required
def admin_database_export():
    table_key = (request.args.get("table") or "citizen_reports").strip()
    if table_key not in DB_SECTIONS:
        return jsonify({"error": "Invalid table for export."}), 400

    _, model, pk_attr = DB_SECTIONS[table_key]
    rows = model.query.order_by(getattr(model, pk_attr).asc()).all()
    dicts = []
    for r in rows:
        d = r.to_dict()
        d.pop("password_hash", None)
        d.pop("reset_token_hash", None)
        d.pop("details_json", None)
        dicts.append(d)

    out = io.StringIO()
    writer = csv.writer(out)
    if dicts:
        headers = list(dicts[0].keys())
        writer.writerow(headers)
        for d in dicts:
            writer.writerow([d.get(h, "") for h in headers])
    else:
        writer.writerow(["No records available"])

    log_admin_audit(session.get("admin_id"), "EXPORT_TABLE_CSV", table_key, "ALL", f"Exported {len(dicts)} rows.")
    filename = f"db_{table_key}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(
        out.getvalue().encode("utf-8"),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@admin_ops_bp.route("/api/admin/database/backup", methods=["POST"])
@login_required
def admin_create_backup():
    backup_dir = current_app.config.get("BACKUP_DIR", Config.BACKUP_DIR)
    os.makedirs(backup_dir, exist_ok=True)
    db_path = _sqlite_db_path()
    if not os.path.exists(db_path):
        return jsonify({"error": "SQLite database file not found."}), 404

    db.session.commit()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    backup_name = f"backup_{stamp}.db"
    backup_path = os.path.join(backup_dir, backup_name)

    # Consistent SQLite backup API
    src_conn = sqlite3.connect(db_path)
    dst_conn = sqlite3.connect(backup_path)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    size_bytes = os.path.getsize(backup_path)
    log_entry = BackupLog(
        backup_type="Manual",
        file_location=backup_path,
        backup_status="Completed",
        file_size_bytes=size_bytes,
        created_by=session.get("username", "syam"),
    )
    db.session.add(log_entry)
    db.session.commit()

    log_admin_audit(
        session.get("admin_id"),
        "CREATE_BACKUP",
        "backup_logs",
        log_entry.backup_id,
        f"Created database backup {backup_name} ({size_bytes} bytes).",
    )
    return jsonify({"message": "Database backup created.", "backup": log_entry.to_dict()}), 201


@admin_ops_bp.route("/api/admin/database/backups", methods=["GET"])
@login_required
def admin_list_backups():
    backups = BackupLog.query.order_by(BackupLog.created_at.desc()).limit(30).all()
    return jsonify({"backups": [b.to_dict() for b in backups]}), 200


@admin_ops_bp.route("/api/admin/database/backups/<int:backup_id>/download", methods=["GET"])
@login_required
def admin_download_backup(backup_id):
    b = db.session.get(BackupLog, backup_id)
    if not b or not os.path.exists(b.file_location):
        return jsonify({"error": "Backup file not found."}), 404
    log_admin_audit(session.get("admin_id"), "DOWNLOAD_BACKUP", "backup_logs", backup_id, f"Downloaded backup #{backup_id}.")
    return send_from_directory(
        os.path.dirname(b.file_location),
        os.path.basename(b.file_location),
        as_attachment=True,
    )


@admin_ops_bp.route("/api/admin/database/restore", methods=["POST"])
@login_required
def admin_restore_backup():
    data = request.get_json(silent=True) or {}
    backup_id = data.get("backup_id")
    confirmed = bool(data.get("confirmed", False))
    admin_password = data.get("admin_password") or ""

    if not confirmed:
        return jsonify({"error": "Administrator confirmation is required before restoring a backup."}), 400
    admin = db.session.get(Admin, session["admin_id"])
    if not admin or not admin.check_password(admin_password):
        return jsonify({"error": "Administrator password verification failed."}), 403
    if not backup_id:
        return jsonify({"error": "backup_id is required."}), 400

    target = db.session.get(BackupLog, int(backup_id))
    if not target or not os.path.exists(target.file_location):
        return jsonify({"error": "Selected backup file does not exist."}), 404

    target_path = target.file_location
    admin_id_val = admin.admin_id

    # Validate backup SQLite integrity before restoring
    try:
        chk_conn = sqlite3.connect(target_path)
        res = chk_conn.execute("PRAGMA integrity_check").fetchone()
        chk_conn.close()
        if not res or str(res[0]).lower() != "ok":
            return jsonify({"error": "Selected backup failed SQLite integrity check."}), 400
    except Exception as exc:
        return jsonify({"error": f"Invalid backup database file: {str(exc)}"}), 400

    db_path = _sqlite_db_path()
    # Create pre-restore safety backup first
    backup_dir = current_app.config.get("BACKUP_DIR", Config.BACKUP_DIR)
    os.makedirs(backup_dir, exist_ok=True)
    safety_path = os.path.join(
        backup_dir,
        f"pre_restore_safety_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')}.db",
    )
    if os.path.exists(db_path):
        shutil.copy2(db_path, safety_path)
        db.session.add(
            BackupLog(
                backup_type="Pre-Restore Safety",
                file_location=safety_path,
                backup_status="Completed",
                file_size_bytes=os.path.getsize(safety_path),
                created_by=session.get("username", "syam"),
            )
        )
        db.session.commit()

    db.session.remove()
    db.engine.dispose()

    src_conn = sqlite3.connect(target_path)
    dst_conn = sqlite3.connect(db_path)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    log_admin_audit(
        admin_id_val,
        "RESTORE_BACKUP",
        "backup_logs",
        backup_id,
        f"Restored database from backup #{backup_id} after safety backup.",
    )
    return jsonify({"message": f"Database restored from backup #{backup_id} (pre-restore safety backup saved)."}), 200


@admin_ops_bp.route("/api/admin/audit-logs", methods=["GET"])
@login_required
def admin_audit_logs():
    logs = AdminAuditLog.query.order_by(AdminAuditLog.timestamp.desc()).limit(100).all()
    return jsonify({"logs": [l.to_dict() for l in logs]}), 200


@admin_ops_bp.route("/api/admin/security-logs", methods=["GET"])
@login_required
def admin_security_logs():
    logs = SecurityLog.query.order_by(SecurityLog.timestamp.desc()).limit(100).all()
    return jsonify({"logs": [l.to_dict() for l in logs]}), 200


@admin_ops_bp.route("/api/admin/notifications", methods=["GET"])
@login_required
def admin_notifications():
    notifs = Notification.query.filter_by(target_role="ADMIN").order_by(Notification.created_at.desc()).limit(30).all()
    return jsonify({"notifications": [n.to_dict() for n in notifs]}), 200
