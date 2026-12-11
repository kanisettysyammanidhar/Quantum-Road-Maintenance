from flask import Blueprint, jsonify, request
from database.db import db
from database.models import AppSetting, Maintenance, OptimizationRun, Road, Schedule
from routes.auth import login_required
from services.analytics import (
    get_dashboard_charts,
    get_dashboard_stats,
    get_notifications,
    get_settings_dict,
)

dashboard_bp = Blueprint("dashboard", __name__)


@dashboard_bp.route("/api/dashboard/stats", methods=["GET"])
@login_required
def dashboard_stats():
    return jsonify(get_dashboard_stats()), 200


@dashboard_bp.route("/api/dashboard/charts", methods=["GET"])
@login_required
def dashboard_charts():
    return jsonify(get_dashboard_charts()), 200


@dashboard_bp.route("/api/dashboard/overview", methods=["GET"])
@login_required
def dashboard_overview():
    recent_maintenance = [
        m.to_dict()
        for m in Maintenance.query.order_by(Maintenance.created_at.desc()).limit(6).all()
    ]
    high_priority_alerts = [
        r.to_dict()
        for r in Road.query.filter(
            Road.priority.in_(["Emergency", "High"]),
            Road.maintenance_status != "Completed",
        )
        .order_by(Road.road_id.asc())
        .limit(6)
        .all()
    ]
    upcoming_schedules = [
        s.to_dict()
        for s in Schedule.query.filter(
            Schedule.schedule_status.in_(["Recommended", "Approved", "In Progress"])
        )
        .order_by(Schedule.maintenance_date.asc(), Schedule.start_time.asc())
        .limit(6)
        .all()
    ]
    latest_runs = [
        r.to_dict()
        for r in OptimizationRun.query.order_by(OptimizationRun.created_at.desc()).limit(4).all()
    ]
    notifications = get_notifications()

    return jsonify(
        {
            "recent_maintenance": recent_maintenance,
            "high_priority_alerts": high_priority_alerts,
            "upcoming_schedules": upcoming_schedules,
            "latest_optimization_results": latest_runs,
            "notifications": notifications,
        }
    ), 200


@dashboard_bp.route("/api/settings", methods=["GET"])
@login_required
def get_settings():
    return jsonify({"settings": get_settings_dict()}), 200


@dashboard_bp.route("/api/settings", methods=["PUT"])
@login_required
def update_settings():
    data = request.get_json(silent=True) or {}
    allowed_keys = {
        "w1_traffic",
        "w2_cost",
        "w3_priority",
        "w4_conflict",
        "default_budget",
        "max_qaoa_roads",
        "qaoa_reps",
    }
    for key in allowed_keys:
        if key in data:
            try:
                val = float(data[key])
                if val < 0:
                    return jsonify({"error": f"{key} must be non-negative."}), 400
                if key == "max_qaoa_roads" and (val < 2 or val > 6):
                    return jsonify({"error": "max_qaoa_roads must be between 2 and 6 for simulation speed."}), 400
                if key == "qaoa_reps" and (val < 1 or val > 3):
                    return jsonify({"error": "qaoa_reps must be between 1 and 3."}), 400
            except (TypeError, ValueError):
                return jsonify({"error": f"Invalid numeric value for {key}."}), 400

            setting = AppSetting.query.get(key)
            str_val = str(int(val)) if key in ("max_qaoa_roads", "qaoa_reps") else str(val)
            if setting:
                setting.value = str_val
            else:
                db.session.add(AppSetting(key=key, value=str_val))

    db.session.commit()
    return jsonify({"message": "Settings saved successfully.", "settings": get_settings_dict()}), 200
