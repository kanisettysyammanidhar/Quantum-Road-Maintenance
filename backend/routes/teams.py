import re
from flask import Blueprint, jsonify, request, session
from database.db import db
from database.models import MaintenanceTeam
from routes.auth import login_required
from services.security import (
    log_admin_audit,
    log_security_event,
    sanitize_text,
    validate_password_strength,
)

teams_bp = Blueprint("teams", __name__)

VALID_AVAILABILITY = {"Available", "Busy", "On Leave"}


def _slugify_team_username(team_name: str) -> str:
    slug = re.sub(r"[^a-z0-9_]+", "_", (team_name or "").strip().lower()).strip("_")
    return slug[:60] if len(slug) >= 3 else f"team_{slug}"


@teams_bp.route("/api/teams", methods=["GET"])
@login_required
def list_teams():
    teams = MaintenanceTeam.query.order_by(MaintenanceTeam.team_id.asc()).all()
    return jsonify({"teams": [t.to_dict() for t in teams]}), 200


@teams_bp.route("/api/teams", methods=["POST"])
@login_required
def create_team():
    """Admin-only creation of a Maintenance Team account with login username and password."""
    data = request.get_json(silent=True) or {}
    team_name = sanitize_text(data.get("team_name") or "", 100)
    raw_username = sanitize_text(data.get("username") or "", 80).lower()
    password = data.get("password") or ""
    email = sanitize_text(data.get("email") or "", 150).lower()
    phone = sanitize_text(data.get("phone") or "", 40)
    specialization = sanitize_text(data.get("specialization") or "General Road Maintenance", 150)
    availability = data.get("availability_status", "Available")

    if not team_name:
        return jsonify({"error": "Team name is required."}), 400
    if availability not in VALID_AVAILABILITY:
        return jsonify({"error": "Availability must be Available, Busy, or On Leave."}), 400
    if MaintenanceTeam.query.filter_by(team_name=team_name).first():
        return jsonify({"error": f"Team '{team_name}' already exists."}), 400

    username = raw_username or _slugify_team_username(team_name)
    if len(username) < 3 or not re.match(r"^[a-z0-9_.-]+$", username):
        return jsonify({"error": "Team username must be at least 3 characters (letters, numbers, _, ., -)."}), 400
    if MaintenanceTeam.query.filter_by(username=username).first():
        return jsonify({"error": f"Team login username '{username}' is already taken."}), 400

    pwd_err = validate_password_strength(password, require_strong=False)
    if pwd_err:
        return jsonify({"error": f"Team password error: {pwd_err}"}), 400

    if not email:
        email = f"{username}@roadauthority.gov.in"

    team = MaintenanceTeam(
        team_name=team_name,
        username=username,
        email=email,
        phone=phone,
        role="MAINTENANCE_TEAM",
        specialization=specialization,
        availability_status=availability,
        is_active=bool(data.get("is_active", True)),
    )
    team.set_password(password)
    db.session.add(team)
    db.session.commit()
    log_admin_audit(
        session.get("admin_id"),
        "CREATE_TEAM",
        "maintenance_teams",
        str(team.team_id),
        f"Admin '{session.get('username', 'syam')}' created maintenance team '{team.team_name}' (username: {team.username}).",
    )
    log_security_event("ADMIN_CREATE_TEAM", "Success", "ADMIN", session.get("username", "syam"), session.get("admin_id"))
    return jsonify({"message": "Maintenance team and login credentials created.", "team": team.to_dict()}), 201


@teams_bp.route("/api/teams/<int:team_id>", methods=["PUT"])
@login_required
def update_team(team_id):
    team = db.session.get(MaintenanceTeam, team_id)
    if not team:
        return jsonify({"error": f"Team #{team_id} not found."}), 404

    data = request.get_json(silent=True) or {}
    if "team_name" in data and data["team_name"].strip():
        new_name = sanitize_text(data["team_name"], 100)
        dup = MaintenanceTeam.query.filter(
            MaintenanceTeam.team_name == new_name, MaintenanceTeam.team_id != team_id
        ).first()
        if dup:
            return jsonify({"error": f"Team '{new_name}' already exists."}), 400
        team.team_name = new_name
    if "username" in data and data["username"].strip():
        new_u = sanitize_text(data["username"], 80).lower()
        if len(new_u) < 3 or not re.match(r"^[a-z0-9_.-]+$", new_u):
            return jsonify({"error": "Team username must be at least 3 valid characters."}), 400
        dup_u = MaintenanceTeam.query.filter(
            MaintenanceTeam.username == new_u, MaintenanceTeam.team_id != team_id
        ).first()
        if dup_u:
            return jsonify({"error": f"Team username '{new_u}' is already in use."}), 400
        team.username = new_u
    if "email" in data:
        team.email = sanitize_text(data.get("email") or "", 150).lower()
    if "phone" in data:
        team.phone = sanitize_text(data.get("phone") or "", 40)
    if "specialization" in data:
        team.specialization = sanitize_text(data.get("specialization") or "", 150) or team.specialization
    if "availability_status" in data:
        if data["availability_status"] not in VALID_AVAILABILITY:
            return jsonify({"error": "Availability must be Available, Busy, or On Leave."}), 400
        team.availability_status = data["availability_status"]
    if "is_active" in data:
        team.is_active = bool(data["is_active"])
    if data.get("password"):
        pwd_err = validate_password_strength(data["password"], require_strong=False)
        if pwd_err:
            return jsonify({"error": pwd_err}), 400
        team.set_password(data["password"])

    db.session.commit()
    log_admin_audit(
        session.get("admin_id"),
        "UPDATE_TEAM",
        "maintenance_teams",
        str(team.team_id),
        f"Updated team '{team.team_name}'.",
    )
    return jsonify({"message": "Maintenance team updated.", "team": team.to_dict()}), 200


@teams_bp.route("/api/teams/<int:team_id>/password", methods=["PUT"])
@login_required
def update_team_password(team_id):
    """Admin-only endpoint to set or reset a maintenance team's login password."""
    team = db.session.get(MaintenanceTeam, team_id)
    if not team:
        return jsonify({"error": f"Team #{team_id} not found."}), 404

    data = request.get_json(silent=True) or {}
    new_password = data.get("new_password") or data.get("password") or ""
    pwd_err = validate_password_strength(new_password, require_strong=False)
    if pwd_err:
        return jsonify({"error": pwd_err}), 400

    team.set_password(new_password)
    db.session.commit()
    log_admin_audit(
        session.get("admin_id"),
        "RESET_TEAM_PASSWORD",
        "maintenance_teams",
        str(team.team_id),
        f"Admin '{session.get('username', 'syam')}' set new login password for '{team.team_name}'.",
    )
    log_security_event("ADMIN_SET_TEAM_PASSWORD", "Success", "ADMIN", team.username or team.team_name, session.get("admin_id"))
    return jsonify({"message": f"Password updated for team '{team.team_name}'."}), 200


@teams_bp.route("/api/teams/<int:team_id>", methods=["DELETE"])
@login_required
def delete_team(team_id):
    team = db.session.get(MaintenanceTeam, team_id)
    if not team:
        return jsonify({"error": f"Team #{team_id} not found."}), 404
    tname = team.team_name
    db.session.delete(team)
    db.session.commit()
    log_admin_audit(
        session.get("admin_id"),
        "DELETE_TEAM",
        "maintenance_teams",
        str(team_id),
        f"Deleted maintenance team '{tname}'.",
    )
    return jsonify({"message": f"Team '{tname}' deleted."}), 200
