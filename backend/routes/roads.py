from flask import Blueprint, jsonify, request
from database.db import db
from database.models import Constraint, Road, Traffic
from routes.auth import login_required

roads_bp = Blueprint("roads", __name__)

VALID_CONDITIONS = {"Good", "Moderate", "Poor", "Critical"}
VALID_TRAFFIC = {"Low", "Medium", "High"}
VALID_PRIORITIES = {"Low", "Medium", "High", "Emergency"}
VALID_STATUSES = {"Pending", "Scheduled", "In Progress", "Completed"}

TRAFFIC_DEFAULT_DISRUPTION = {
    "Low": 25.0,
    "Medium": 55.0,
    "High": 85.0,
}


def _validate_road_payload(data: dict, partial: bool = False):
    errors = []

    if not partial or "road_name" in data:
        if not (data.get("road_name") or "").strip():
            errors.append("Road Name is required.")
    if not partial or "location" in data:
        if not (data.get("location") or "").strip():
            errors.append("Location is required.")
    if not partial or "area" in data:
        if not (data.get("area") or "").strip():
            errors.append("Area is required.")

    if not partial or "road_condition" in data:
        if data.get("road_condition") not in VALID_CONDITIONS:
            errors.append(f"Road Condition must be one of: {', '.join(sorted(VALID_CONDITIONS))}.")

    if not partial or "traffic_level" in data:
        if data.get("traffic_level") not in VALID_TRAFFIC:
            errors.append(f"Traffic Level must be one of: {', '.join(sorted(VALID_TRAFFIC))}.")

    if not partial or "priority" in data:
        if data.get("priority") not in VALID_PRIORITIES:
            errors.append(f"Priority must be one of: {', '.join(sorted(VALID_PRIORITIES))}.")

    if not partial or "maintenance_status" in data:
        status = data.get("maintenance_status", "Pending")
        if status not in VALID_STATUSES:
            errors.append(f"Maintenance Status must be one of: {', '.join(sorted(VALID_STATUSES))}.")

    if not partial or "repair_cost" in data:
        try:
            cost = float(data.get("repair_cost"))
            if cost <= 0:
                errors.append("Estimated Repair Cost must be greater than 0.")
        except (TypeError, ValueError):
            errors.append("Estimated Repair Cost must be a valid number.")

    if not partial or "repair_duration" in data:
        try:
            dur = int(data.get("repair_duration"))
            if dur < 1 or dur > 24:
                errors.append("Repair Duration must be between 1 and 24 hours.")
        except (TypeError, ValueError):
            errors.append("Repair Duration must be a whole number of hours.")

    return errors


def _parse_bool(val) -> bool:
    if isinstance(val, bool):
        return val
    return str(val).strip().lower() in ("true", "yes", "1", "on")


@roads_bp.route("/api/roads", methods=["GET"])
@login_required
def list_roads():
    query = Road.query
    search = (request.args.get("search") or "").strip()
    traffic_level = (request.args.get("traffic_level") or "").strip()
    road_condition = (request.args.get("road_condition") or "").strip()
    priority = (request.args.get("priority") or "").strip()
    maintenance_status = (request.args.get("maintenance_status") or "").strip()

    if search:
        like_term = f"%{search}%"
        query = query.filter(
            db.or_(
                Road.road_name.ilike(like_term),
                Road.location.ilike(like_term),
                Road.area.ilike(like_term),
            )
        )
    if traffic_level:
        query = query.filter(Road.traffic_level == traffic_level)
    if road_condition:
        query = query.filter(Road.road_condition == road_condition)
    if priority:
        query = query.filter(Road.priority == priority)
    if maintenance_status:
        query = query.filter(Road.maintenance_status == maintenance_status)

    roads = query.order_by(Road.road_id.asc()).all()
    return jsonify({"roads": [r.to_dict() for r in roads], "count": len(roads)}), 200


@roads_bp.route("/api/roads/<int:road_id>", methods=["GET"])
@login_required
def get_road(road_id):
    road = Road.query.get(road_id)
    if not road:
        return jsonify({"error": f"Road #{road_id} not found."}), 404
    return jsonify({"road": road.to_dict()}), 200


@roads_bp.route("/api/roads", methods=["POST"])
@login_required
def create_road():
    data = request.get_json(silent=True) or {}
    errors = _validate_road_payload(data, partial=False)
    if errors:
        return jsonify({"error": " ".join(errors), "errors": errors}), 400

    road = Road(
        road_name=data["road_name"].strip(),
        location=data["location"].strip(),
        area=data["area"].strip(),
        road_condition=data["road_condition"],
        traffic_level=data["traffic_level"],
        priority=data["priority"],
        repair_cost=float(data["repair_cost"]),
        repair_duration=int(data["repair_duration"]),
        preferred_team=(data.get("preferred_team") or "Team Alpha").strip(),
        emergency_route=_parse_bool(data.get("emergency_route", False)),
        maintenance_status=data.get("maintenance_status", "Pending"),
        latitude=float(data.get("latitude", 12.9716)),
        longitude=float(data.get("longitude", 77.5946)),
    )
    db.session.add(road)
    db.session.flush()

    # Automatically create an initial Traffic analysis record for the new road
    traffic = Traffic(
        road_id=road.road_id,
        traffic_level=road.traffic_level,
        estimated_disruption=TRAFFIC_DEFAULT_DISRUPTION.get(road.traffic_level, 55.0),
        time_period="Peak Morning (08:00-12:00)" if road.traffic_level == "High" else "Mid-Day (12:00-16:00)",
        alternative_route=f"Parallel detour near {road.area}",
        data_source="Manual Admin Entry",
    )
    db.session.add(traffic)
    db.session.commit()

    return jsonify({"message": "Road created successfully.", "road": road.to_dict()}), 201


@roads_bp.route("/api/roads/<int:road_id>", methods=["PUT"])
@login_required
def update_road(road_id):
    road = Road.query.get(road_id)
    if not road:
        return jsonify({"error": f"Road #{road_id} not found."}), 404

    data = request.get_json(silent=True) or {}
    errors = _validate_road_payload(data, partial=True)
    if errors:
        return jsonify({"error": " ".join(errors), "errors": errors}), 400

    if "road_name" in data:
        road.road_name = data["road_name"].strip()
    if "location" in data:
        road.location = data["location"].strip()
    if "area" in data:
        road.area = data["area"].strip()
    if "road_condition" in data:
        road.road_condition = data["road_condition"]
    if "traffic_level" in data:
        road.traffic_level = data["traffic_level"]
    if "priority" in data:
        road.priority = data["priority"]
    if "repair_cost" in data:
        road.repair_cost = float(data["repair_cost"])
    if "repair_duration" in data:
        road.repair_duration = int(data["repair_duration"])
    if "preferred_team" in data:
        road.preferred_team = (data.get("preferred_team") or "").strip() or None
    if "emergency_route" in data:
        road.emergency_route = _parse_bool(data["emergency_route"])
    if "maintenance_status" in data:
        road.maintenance_status = data["maintenance_status"]
    if "latitude" in data and data["latitude"] not in (None, ""):
        road.latitude = float(data["latitude"])
    if "longitude" in data and data["longitude"] not in (None, ""):
        road.longitude = float(data["longitude"])

    db.session.commit()
    return jsonify({"message": "Road updated successfully.", "road": road.to_dict()}), 200


@roads_bp.route("/api/roads/<int:road_id>", methods=["DELETE"])
@login_required
def delete_road(road_id):
    road = Road.query.get(road_id)
    if not road:
        return jsonify({"error": f"Road #{road_id} not found."}), 404

    # Remove reciprocal conflict constraints referencing this road_id
    Constraint.query.filter_by(constraint_type="conflict_road", constraint_value=str(road_id)).delete()
    db.session.delete(road)
    db.session.commit()
    return jsonify({"message": f"Road '{road.road_name}' deleted successfully."}), 200


@roads_bp.route("/api/constraints", methods=["GET"])
@login_required
def list_constraints():
    constraints = Constraint.query.order_by(Constraint.constraint_id.asc()).all()
    return jsonify({"constraints": [c.to_dict() for c in constraints]}), 200


@roads_bp.route("/api/constraints", methods=["POST"])
@login_required
def add_constraint():
    data = request.get_json(silent=True) or {}
    road_id = data.get("road_id")
    constraint_type = (data.get("constraint_type") or "").strip()
    constraint_value = str(data.get("constraint_value") or "").strip()

    if not road_id or not constraint_type or not constraint_value:
        return jsonify({"error": "road_id, constraint_type, and constraint_value are required."}), 400

    road = Road.query.get(int(road_id))
    if not road:
        return jsonify({"error": f"Road #{road_id} not found."}), 404

    constraint = Constraint(
        road_id=int(road_id),
        constraint_type=constraint_type,
        constraint_value=constraint_value,
    )
    db.session.add(constraint)
    db.session.commit()
    return jsonify({"message": "Constraint added.", "constraint": constraint.to_dict()}), 201


@roads_bp.route("/api/constraints/<int:constraint_id>", methods=["DELETE"])
@login_required
def delete_constraint(constraint_id):
    c = Constraint.query.get(constraint_id)
    if not c:
        return jsonify({"error": "Constraint not found."}), 404
    db.session.delete(c)
    db.session.commit()
    return jsonify({"message": "Constraint removed."}), 200
