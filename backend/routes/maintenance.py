from flask import Blueprint, jsonify, request
from database.db import db
from database.models import Maintenance, Road
from routes.auth import login_required

maintenance_bp = Blueprint("maintenance", __name__)

VALID_STATUSES = {"Pending", "Scheduled", "In Progress", "Completed"}


@maintenance_bp.route("/api/maintenance", methods=["GET"])
@login_required
def list_maintenance():
    records = Maintenance.query.order_by(Maintenance.created_at.desc()).all()
    return jsonify({"maintenance": [m.to_dict() for m in records]}), 200


@maintenance_bp.route("/api/maintenance", methods=["POST"])
@login_required
def create_maintenance():
    data = request.get_json(silent=True) or {}
    road_id = data.get("road_id")
    assigned_team = (data.get("assigned_team") or "").strip()
    status = data.get("maintenance_status", "Pending")
    notes = (data.get("notes") or "").strip()

    if not road_id or not assigned_team:
        return jsonify({"error": "Road and assigned team are required."}), 400

    road = Road.query.get(int(road_id))
    if not road:
        return jsonify({"error": f"Road #{road_id} not found."}), 404

    if status not in VALID_STATUSES:
        return jsonify({"error": "Invalid maintenance status."}), 400

    try:
        cost = float(data.get("repair_cost", road.repair_cost))
        duration = int(data.get("repair_duration", road.repair_duration))
        if cost <= 0 or duration < 1:
            return jsonify({"error": "Repair cost and duration must be positive."}), 400
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid repair cost or duration."}), 400

    record = Maintenance(
        road_id=road.road_id,
        assigned_team=assigned_team,
        repair_cost=cost,
        repair_duration=duration,
        maintenance_status=status,
        notes=notes,
    )
    road.maintenance_status = status
    road.preferred_team = assigned_team
    db.session.add(record)
    db.session.commit()

    return jsonify({"message": "Maintenance record created.", "maintenance": record.to_dict()}), 201


@maintenance_bp.route("/api/maintenance/<int:maintenance_id>", methods=["PUT"])
@login_required
def update_maintenance(maintenance_id):
    record = Maintenance.query.get(maintenance_id)
    if not record:
        return jsonify({"error": f"Maintenance record #{maintenance_id} not found."}), 404

    data = request.get_json(silent=True) or {}
    if "assigned_team" in data and data["assigned_team"].strip():
        record.assigned_team = data["assigned_team"].strip()
    if "repair_cost" in data:
        try:
            cost = float(data["repair_cost"])
            if cost <= 0:
                return jsonify({"error": "Repair cost must be positive."}), 400
            record.repair_cost = cost
        except (TypeError, ValueError):
            return jsonify({"error": "Invalid repair cost."}), 400
    if "repair_duration" in data:
        try:
            dur = int(data["repair_duration"])
            if dur < 1:
                return jsonify({"error": "Repair duration must be at least 1 hour."}), 400
            record.repair_duration = dur
        except (TypeError, ValueError):
            return jsonify({"error": "Invalid repair duration."}), 400
    if "maintenance_status" in data:
        if data["maintenance_status"] not in VALID_STATUSES:
            return jsonify({"error": "Invalid maintenance status."}), 400
        record.maintenance_status = data["maintenance_status"]
        if record.road:
            record.road.maintenance_status = data["maintenance_status"]
    if "notes" in data:
        record.notes = (data.get("notes") or "").strip()

    db.session.commit()
    return jsonify({"message": "Maintenance record updated.", "maintenance": record.to_dict()}), 200
