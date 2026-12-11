from flask import Blueprint, jsonify, request
from database.db import db
from database.models import Maintenance, MaintenanceTeam, Road, Schedule
from routes.auth import login_required

schedules_bp = Blueprint("schedules", __name__)

VALID_SCHEDULE_STATUSES = {"Recommended", "Approved", "In Progress", "Completed", "Cancelled"}


@schedules_bp.route("/api/schedules", methods=["GET"])
@login_required
def list_schedules():
    status_filter = (request.args.get("status") or "").strip()
    query = Schedule.query
    if status_filter:
        query = query.filter(Schedule.schedule_status == status_filter)
    schedules = query.order_by(Schedule.maintenance_date.asc(), Schedule.start_time.asc()).all()
    return jsonify({"schedules": [s.to_dict() for s in schedules]}), 200


@schedules_bp.route("/api/schedules", methods=["POST"])
@login_required
def create_or_save_schedules():
    """
    Create a single schedule OR save a batch of generated optimization schedules.
    Protects existing Approved schedules unless `force_overwrite=True` is explicitly confirmed.
    """
    data = request.get_json(silent=True) or {}
    items = data.get("schedules")
    force_overwrite = bool(data.get("force_overwrite", False))

    if items is None:
        # Single schedule creation
        items = [data]

    if not items:
        return jsonify({"error": "No schedule items provided."}), 400

    road_ids = [int(item["road_id"]) for item in items if item.get("road_id")]
    existing_approved = Schedule.query.filter(
        Schedule.road_id.in_(road_ids),
        Schedule.schedule_status == "Approved",
    ).all()

    if existing_approved and not force_overwrite:
        conflict_names = [s.road.road_name if s.road else f"Road #{s.road_id}" for s in existing_approved]
        return jsonify(
            {
                "error": (
                    "Cannot overwrite existing Approved schedule(s) without confirmation: "
                    + ", ".join(conflict_names)
                ),
                "requires_confirmation": True,
                "approved_roads": conflict_names,
            }
        ), 409

    saved = []
    for item in items:
        road_id = int(item["road_id"])
        road = Road.query.get(road_id)
        if not road:
            return jsonify({"error": f"Road #{road_id} not found."}), 404

        team_id = item.get("team_id")
        if team_id:
            team = MaintenanceTeam.query.get(int(team_id))
            team_id = team.team_id if team else None

        # Remove previous Recommended or Cancelled (or Approved if force_overwrite=True) for this road
        stale_statuses = ["Recommended", "Cancelled"]
        if force_overwrite:
            stale_statuses.append("Approved")
        Schedule.query.filter(
            Schedule.road_id == road_id,
            Schedule.schedule_status.in_(stale_statuses),
        ).delete(synchronize_session=False)

        sched = Schedule(
            road_id=road_id,
            team_id=team_id,
            maintenance_date=str(item.get("maintenance_date", "")).strip(),
            start_time=str(item.get("start_time", "22:00")).strip(),
            end_time=str(item.get("end_time", "04:00")).strip(),
            slot_label=str(item.get("slot_label", "")).strip(),
            estimated_cost=float(item.get("estimated_cost", road.repair_cost)),
            expected_disruption=float(item.get("expected_disruption", 50.0)),
            optimization_method=str(item.get("optimization_method", "Classical")),
            objective_score=float(item.get("objective_score", 0.0)),
            schedule_status=item.get("schedule_status", "Recommended"),
            explanation=str(item.get("explanation", "")),
        )
        db.session.add(sched)
        if sched.schedule_status in ("Approved", "Recommended"):
            road.maintenance_status = "Scheduled"
        saved.append(sched)

    db.session.commit()
    return jsonify(
        {
            "message": f"Saved {len(saved)} schedule(s) successfully.",
            "schedules": [s.to_dict() for s in saved],
        }
    ), 201


@schedules_bp.route("/api/schedules/<int:schedule_id>", methods=["PUT"])
@login_required
def update_schedule(schedule_id):
    sched = Schedule.query.get(schedule_id)
    if not sched:
        return jsonify({"error": f"Schedule #{schedule_id} not found."}), 404

    data = request.get_json(silent=True) or {}

    if "team_id" in data:
        if data["team_id"] is None or data["team_id"] == "":
            sched.team_id = None
        else:
            team = MaintenanceTeam.query.get(int(data["team_id"]))
            if not team:
                return jsonify({"error": "Selected team not found."}), 404
            sched.team_id = team.team_id

    if "maintenance_date" in data and data["maintenance_date"]:
        sched.maintenance_date = str(data["maintenance_date"]).strip()
    if "start_time" in data and data["start_time"]:
        sched.start_time = str(data["start_time"]).strip()
    if "end_time" in data and data["end_time"]:
        sched.end_time = str(data["end_time"]).strip()
    if "slot_label" in data:
        sched.slot_label = str(data["slot_label"]).strip()
    if "explanation" in data:
        sched.explanation = str(data["explanation"]).strip()

    if "schedule_status" in data:
        new_status = data["schedule_status"]
        if new_status not in VALID_SCHEDULE_STATUSES:
            return jsonify({"error": "Invalid schedule status."}), 400

        sched.schedule_status = new_status
        if sched.road:
            if new_status == "Approved":
                sched.road.maintenance_status = "Scheduled"
            elif new_status == "In Progress":
                sched.road.maintenance_status = "In Progress"
            elif new_status == "Completed":
                sched.road.maintenance_status = "Completed"
            elif new_status == "Cancelled":
                sched.road.maintenance_status = "Pending"

        # Log transition in Maintenance table for operational tracking
        if new_status in ("Approved", "In Progress", "Completed") and sched.road:
            m_status = "Scheduled" if new_status == "Approved" else new_status
            existing_m = Maintenance.query.filter_by(road_id=sched.road_id).first()
            team_name = sched.team.team_name if sched.team else "Unassigned"
            if existing_m:
                existing_m.maintenance_status = m_status
                existing_m.assigned_team = team_name
            else:
                db.session.add(
                    Maintenance(
                        road_id=sched.road_id,
                        assigned_team=team_name,
                        repair_cost=sched.estimated_cost,
                        repair_duration=sched.road.repair_duration,
                        maintenance_status=m_status,
                        notes=f"Schedule #{sched.schedule_id} updated to {new_status}.",
                    )
                )

    db.session.commit()
    return jsonify({"message": "Schedule updated successfully.", "schedule": sched.to_dict()}), 200


@schedules_bp.route("/api/schedules/<int:schedule_id>", methods=["DELETE"])
@login_required
def delete_schedule(schedule_id):
    sched = Schedule.query.get(schedule_id)
    if not sched:
        return jsonify({"error": f"Schedule #{schedule_id} not found."}), 404
    db.session.delete(sched)
    db.session.commit()
    return jsonify({"message": "Schedule deleted."}), 200
