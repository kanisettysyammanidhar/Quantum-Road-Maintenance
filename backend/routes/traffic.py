from flask import Blueprint, jsonify, request
from database.db import db
from database.models import Road, Traffic
from routes.auth import login_required

traffic_bp = Blueprint("traffic", __name__)

VALID_LEVELS = {"Low", "Medium", "High"}


@traffic_bp.route("/api/traffic", methods=["GET"])
@login_required
def list_traffic():
    records = Traffic.query.order_by(Traffic.estimated_disruption.desc()).all()
    items = [t.to_dict() for t in records]

    heavy_traffic_roads = [t for t in items if t["traffic_level"] == "High"]
    off_peak_candidates = [
        t for t in items if t["traffic_level"] in ("High", "Medium") and t["estimated_disruption"] >= 50
    ]

    return jsonify(
        {
            "traffic": items,
            "summary": {
                "total_records": len(items),
                "heavy_traffic_count": len(heavy_traffic_roads),
                "off_peak_recommended_count": len(off_peak_candidates),
                "average_disruption": round(
                    sum(t["estimated_disruption"] for t in items) / len(items), 2
                )
                if items
                else 0.0,
                "data_disclaimer": (
                    "Traffic metrics shown are simulated academic sample data or manually "
                    "entered values, not live external traffic API feeds."
                ),
            },
        }
    ), 200


@traffic_bp.route("/api/traffic", methods=["POST"])
@login_required
def add_or_update_traffic():
    data = request.get_json(silent=True) or {}
    road_id = data.get("road_id")
    traffic_level = data.get("traffic_level")
    time_period = (data.get("time_period") or "").strip()
    alternative_route = (data.get("alternative_route") or "").strip()

    if not road_id:
        return jsonify({"error": "Road selection is required."}), 400
    road = Road.query.get(int(road_id))
    if not road:
        return jsonify({"error": f"Road #{road_id} not found."}), 404

    if traffic_level not in VALID_LEVELS:
        return jsonify({"error": "Traffic level must be Low, Medium, or High."}), 400

    try:
        estimated_disruption = float(data.get("estimated_disruption"))
        if estimated_disruption < 0 or estimated_disruption > 100:
            return jsonify({"error": "Estimated disruption must be between 0 and 100."}), 400
    except (TypeError, ValueError):
        return jsonify({"error": "Estimated disruption must be a valid number."}), 400

    if not time_period:
        time_period = "Night Off-Peak (22:00-04:00)" if traffic_level == "High" else "Mid-Day (12:00-16:00)"

    existing = Traffic.query.filter_by(road_id=road.road_id).first()
    if existing:
        existing.traffic_level = traffic_level
        existing.estimated_disruption = estimated_disruption
        existing.time_period = time_period
        if alternative_route:
            existing.alternative_route = alternative_route
        existing.data_source = "Manual Admin Entry"
        record = existing
    else:
        record = Traffic(
            road_id=road.road_id,
            traffic_level=traffic_level,
            estimated_disruption=estimated_disruption,
            time_period=time_period,
            alternative_route=alternative_route or f"Alternate corridor near {road.area}",
            data_source="Manual Admin Entry",
        )
        db.session.add(record)

    # Keep Road's traffic level synchronized
    road.traffic_level = traffic_level
    db.session.commit()

    return jsonify(
        {
            "message": "Traffic analysis record saved.",
            "traffic": record.to_dict(),
        }
    ), 201
