from functools import wraps
from flask import Blueprint, current_app, jsonify, request, session

from config import Config
from database.db import db
from database.models import (
    CitizenReport,
    Maintenance,
    MaintenanceProof,
    MaintenanceTeam,
    Notification,
    ReportUpdate,
    Road,
    Schedule,
)
from services.security import (
    check_login_lockout,
    ensure_csrf_token,
    log_security_event,
    record_login_attempt,
    sanitize_text,
    utc_now_naive,
    validate_and_save_image,
)

team_portal_bp = Blueprint("team_portal", __name__)

VALID_TEAM_STATUSES = {"Scheduled", "In Progress", "Completed"}


def team_required(f):
    """Decorator protecting Maintenance Team portal endpoints."""
    @wraps(f)
    def decorated(*args, **kwargs):
        tid = session.get("team_id")
        if not tid or session.get("auth_role") != "MAINTENANCE_TEAM":
            return jsonify({"error": "Maintenance team authentication required."}), 401
        team = db.session.get(MaintenanceTeam, tid)
        if not team or not team.is_active:
            session.pop("team_id", None)
            if session.get("auth_role") == "MAINTENANCE_TEAM":
                session.pop("auth_role", None)
            return jsonify({"error": "Maintenance team account is inactive."}), 401
        return f(*args, **kwargs)

    return decorated


@team_portal_bp.route("/api/team/login", methods=["POST"])
def team_login():
    data = request.get_json(silent=True) or {}
    identifier = sanitize_text(data.get("username") or "", 80)
    password = data.get("password") or ""

    if not identifier or not password:
        return jsonify({"error": "Team username and password are required."}), 400

    locked, rem = check_login_lockout("MAINTENANCE_TEAM", identifier)
    if locked:
        log_security_event("TEAM_LOGIN", "Blocked (Rate Limit)", "MAINTENANCE_TEAM", identifier)
        return jsonify(
            {"error": f"Too many failed attempts. Try again in {max(1, rem // 60 + 1)} minute(s)."}
        ), 429

    team = MaintenanceTeam.query.filter(
        db.or_(MaintenanceTeam.username == identifier, MaintenanceTeam.team_name == identifier)
    ).first()
    if not team or not team.check_password(password):
        record_login_attempt("MAINTENANCE_TEAM", identifier, success=False)
        log_security_event("TEAM_LOGIN", "Failed (Invalid Credentials)", "MAINTENANCE_TEAM", identifier)
        return jsonify({"error": "Invalid team username or password."}), 401

    if not team.is_active:
        return jsonify({"error": "This maintenance team account is disabled."}), 403

    record_login_attempt("MAINTENANCE_TEAM", identifier, success=True)
    team.last_login_at = utc_now_naive()
    db.session.commit()

    session.permanent = True
    session["team_id"] = team.team_id
    session["team_name"] = team.team_name
    session["auth_role"] = "MAINTENANCE_TEAM"
    csrf_token = ensure_csrf_token()
    log_security_event("TEAM_LOGIN", "Success", "MAINTENANCE_TEAM", team.username or team.team_name)

    return jsonify(
        {
            "message": "Maintenance team login successful.",
            "authenticated": True,
            "role": "MAINTENANCE_TEAM",
            "csrf_token": csrf_token,
            "team": team.to_dict(),
        }
    ), 200


@team_portal_bp.route("/api/team/logout", methods=["POST"])
def team_logout():
    tname = session.get("team_name", "")
    if tname:
        log_security_event("TEAM_LOGOUT", "Success", "MAINTENANCE_TEAM", tname)
    session.pop("team_id", None)
    session.pop("team_name", None)
    if session.get("auth_role") == "MAINTENANCE_TEAM":
        session.pop("auth_role", None)
    return jsonify({"message": "Team logged out.", "authenticated": False}), 200


@team_portal_bp.route("/api/team/session", methods=["GET"])
def team_session():
    tid = session.get("team_id")
    if not tid or session.get("auth_role") != "MAINTENANCE_TEAM":
        return jsonify({"authenticated": False, "team": None}), 200
    team = db.session.get(MaintenanceTeam, tid)
    if not team or not team.is_active:
        return jsonify({"authenticated": False, "team": None}), 200
    return jsonify(
        {
            "authenticated": True,
            "role": "MAINTENANCE_TEAM",
            "csrf_token": ensure_csrf_token(),
            "team": team.to_dict(),
        }
    ), 200


@team_portal_bp.route("/api/maintenance/jobs", methods=["GET"])
@team_required
def list_team_jobs():
    """Return ONLY complaint jobs and scheduled roadwork assigned to the logged-in team."""
    tid = session["team_id"]
    team = db.session.get(MaintenanceTeam, tid)

    assigned_reports = (
        CitizenReport.query.filter_by(assigned_team_id=tid, is_archived=False)
        .order_by(CitizenReport.created_at.desc())
        .all()
    )
    assigned_schedules = (
        Schedule.query.filter_by(team_id=tid, is_archived=False)
        .order_by(Schedule.maintenance_date.asc(), Schedule.start_time.asc())
        .all()
    )
    notifs = (
        Notification.query.filter_by(team_id=tid, target_role="MAINTENANCE_TEAM")
        .order_by(Notification.created_at.desc())
        .limit(15)
        .all()
    )

    jobs = []
    for rep in assigned_reports:
        d = rep.to_dict(include_details=True)
        sched = Schedule.query.filter_by(road_id=rep.road_id, team_id=tid, is_archived=False).first() if rep.road_id else None
        d["schedule"] = sched.to_dict() if sched else None
        d["directions_url"] = f"https://www.openstreetmap.org/directions?to={rep.latitude},{rep.longitude}"
        jobs.append(d)

    sched_jobs = []
    for s in assigned_schedules:
        sd = s.to_dict()
        if s.road:
            sd["latitude"] = s.road.latitude
            sd["longitude"] = s.road.longitude
            sd["directions_url"] = f"https://www.openstreetmap.org/directions?to={s.road.latitude},{s.road.longitude}"
        sched_jobs.append(sd)

    return jsonify(
        {
            "team": team.to_dict(),
            "complaint_jobs": jobs,
            "scheduled_jobs": sched_jobs,
            "notifications": [n.to_dict() for n in notifs],
        }
    ), 200


@team_portal_bp.route("/api/maintenance/jobs/<int:report_id>/status", methods=["PUT"])
@team_required
def update_team_job_status(report_id):
    tid = session["team_id"]
    team = db.session.get(MaintenanceTeam, tid)
    rep = db.session.get(CitizenReport, report_id)
    if not rep or rep.is_archived:
        return jsonify({"error": "Assigned complaint job not found."}), 404
    if rep.assigned_team_id != tid:
        return jsonify({"error": "Forbidden: This job is not assigned to your maintenance team."}), 403

    data = request.get_json(silent=True) or {}
    new_status = data.get("status")
    remarks = sanitize_text(data.get("remarks") or "", 500)
    if new_status not in VALID_TEAM_STATUSES:
        return jsonify({"error": "Status must be Scheduled, In Progress, or Completed."}), 400

    rep.status = new_status
    if remarks:
        rep.admin_notes = remarks

    if rep.road_id:
        road = db.session.get(Road, rep.road_id)
        if road:
            road.maintenance_status = new_status
        sched = Schedule.query.filter_by(road_id=rep.road_id, team_id=tid).first()
        if sched:
            sched.schedule_status = new_status if new_status != "Scheduled" else "Approved"
        maint = Maintenance.query.filter_by(road_id=rep.road_id).first()
        if maint:
            maint.maintenance_status = new_status
            if remarks:
                maint.notes = remarks

    db.session.add(
        ReportUpdate(
            report_id=rep.report_id,
            status=new_status,
            remarks=remarks or f"Progress updated to {new_status} by {team.team_name}.",
            updated_by=team.team_name,
        )
    )
    db.session.add(
        Notification(
            user_id=rep.user_id,
            report_id=rep.report_id,
            target_role="CITIZEN",
            title=f"Repair {new_status}: {rep.complaint_id}",
            message=f"{team.team_name} updated your complaint on {rep.road_name or rep.location_name} to {new_status}.",
        )
    )
    db.session.add(
        Notification(
            target_role="ADMIN",
            report_id=rep.report_id,
            title=f"Team Progress ({rep.complaint_id}): {new_status}",
            message=f"{team.team_name} marked {rep.road_name or rep.location_name} as {new_status}.",
        )
    )
    db.session.commit()

    return jsonify({"message": f"Job updated to {new_status}.", "job": rep.to_dict(include_details=True)}), 200


@team_portal_bp.route("/api/maintenance/jobs/<int:report_id>/proof", methods=["POST"])
@team_required
def upload_team_completion_proof(report_id):
    tid = session["team_id"]
    team = db.session.get(MaintenanceTeam, tid)
    rep = db.session.get(CitizenReport, report_id)
    if not rep or rep.is_archived:
        return jsonify({"error": "Assigned job not found."}), 404
    if rep.assigned_team_id != tid:
        return jsonify({"error": "Forbidden: You can only upload completion proof for jobs assigned to your team."}), 403

    photo = request.files.get("photo")
    remarks = sanitize_text(request.form.get("completion_remarks") or "Repair work completed.", 500)
    if not photo or not photo.filename:
        return jsonify({"error": "A completion photograph (JPG, JPEG, PNG, or WebP) is required."}), 400

    proof_dir = current_app.config.get("PROOF_UPLOAD_DIR", Config.PROOF_UPLOAD_DIR)
    fname, err = validate_and_save_image(photo, proof_dir, prefix=f"proof_t{tid}")
    if err:
        return jsonify({"error": err}), 400

    proof = MaintenanceProof(
        report_id=rep.report_id,
        road_id=rep.road_id,
        team_id=tid,
        photo_path=fname,
        completion_remarks=remarks,
    )
    db.session.add(proof)

    mark_completed = str(request.form.get("mark_completed", "true")).lower() in ("true", "1", "yes")
    if mark_completed:
        rep.status = "Completed"
        rep.admin_notes = remarks
        if rep.road_id:
            road = db.session.get(Road, rep.road_id)
            if road:
                road.maintenance_status = "Completed"
            sched = Schedule.query.filter_by(road_id=rep.road_id, team_id=tid).first()
            if sched:
                sched.schedule_status = "Completed"

        db.session.add(
            ReportUpdate(
                report_id=rep.report_id,
                status="Completed",
                remarks=f"Completion photo uploaded by {team.team_name}: {remarks}",
                updated_by=team.team_name,
            )
        )
        db.session.add(
            Notification(
                user_id=rep.user_id,
                report_id=rep.report_id,
                target_role="CITIZEN",
                title=f"Repair Completed: {rep.complaint_id}",
                message=f"{team.team_name} completed repair work on {rep.road_name or rep.location_name} and uploaded completion proof.",
            )
        )

    db.session.commit()
    return jsonify(
        {
            "message": "Completion proof uploaded successfully.",
            "proof": proof.to_dict(),
            "job": rep.to_dict(include_details=True),
        }
    ), 201


@team_portal_bp.route("/api/maintenance/schedules/<int:schedule_id>/status", methods=["PUT"])
@team_required
def update_team_schedule_status(schedule_id):
    tid = session["team_id"]
    team = db.session.get(MaintenanceTeam, tid)
    sched = db.session.get(Schedule, schedule_id)
    if not sched or sched.is_archived:
        return jsonify({"error": "Assigned schedule not found."}), 404
    if sched.team_id != tid:
        return jsonify({"error": "Forbidden: This schedule is assigned to another team."}), 403

    data = request.get_json(silent=True) or {}
    new_status = data.get("status")
    if new_status not in ("In Progress", "Completed"):
        return jsonify({"error": "Status must be In Progress or Completed."}), 400

    sched.schedule_status = new_status
    if sched.road:
        sched.road.maintenance_status = new_status
    db.session.commit()
    return jsonify({"message": f"Schedule #{schedule_id} marked {new_status} by {team.team_name}.", "schedule": sched.to_dict()}), 200
