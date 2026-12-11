"""
Maps, geocoding, reverse geocoding, consent, and privacy-respecting Live Location Sharing APIs.
"""

import json
import math
import time
import urllib.parse
import urllib.request
from datetime import timedelta

from flask import Blueprint, jsonify, request, session

from config import Config
from database.db import db
from database.models import (
    CitizenReport,
    LiveLocation,
    LocationSharingSession,
    Notification,
    Road,
    User,
)
from routes.auth import login_required
from services.security import log_admin_audit, log_security_event, utc_now_naive

maps_bp = Blueprint("maps_location", __name__)

_LAST_NOMINATIM_TS = 0.0

LOCAL_LANDMARKS = [
    ("Zone A", 12.9716, 77.5946, "Zone A - Central Business District, Bengaluru"),
    ("Zone B", 12.9850, 77.6150, "Zone B - Tech Park & Knowledge Corridor, Bengaluru"),
    ("Zone C", 12.9560, 77.5980, "Zone C - Riverfront & Green Belt, Bengaluru"),
    ("Zone D", 12.9750, 77.6000, "Zone D - Airport & Industrial Link, Bengaluru"),
    ("Indiranagar", 12.9784, 77.6408, "Indiranagar, Bengaluru, Karnataka"),
    ("Koramangala", 12.9352, 77.6245, "Koramangala, Bengaluru, Karnataka"),
    ("Whitefield", 12.9698, 77.7500, "Whitefield, Bengaluru, Karnataka"),
    ("Jayanagar", 12.9308, 77.5838, "Jayanagar, Bengaluru, Karnataka"),
    ("Electronic City", 12.8399, 77.6770, "Electronic City, Bengaluru, Karnataka"),
    ("Hebbal", 13.0358, 77.5970, "Hebbal, Bengaluru, Karnataka"),
    ("Yelahanka", 13.1007, 77.5963, "Yelahanka, Bengaluru, Karnataka"),
    ("Rajajinagar", 12.9982, 77.5530, "Rajajinagar, Bengaluru, Karnataka"),
    ("HSR Layout", 12.9121, 77.6446, "HSR Layout, Bengaluru, Karnataka"),
    ("BTM Layout", 12.9166, 77.6101, "BTM Layout, Bengaluru, Karnataka"),
    ("Marathahalli", 12.9591, 77.6974, "Marathahalli, Bengaluru, Karnataka"),
    ("Malleshwaram", 13.0031, 77.5643, "Malleshwaram, Bengaluru, Karnataka"),
    ("Majestic", 12.9767, 77.5713, "Majestic / Kempegowda Bus Terminus, Bengaluru"),
]


def _require_citizen():
    uid = session.get("user_id")
    if not uid or session.get("auth_role") not in ("CITIZEN", None):
        return None
    user = db.session.get(User, uid)
    if not user or not user.is_active:
        return None
    return user


def _local_candidates(query_str: str):
    q = (query_str or "").strip().lower()
    if len(q) < 2:
        return []
    candidates = []
    seen = set()

    for r in Road.query.filter_by(is_archived=False).all():
        hay = f"{r.road_name} {r.location} {r.area}".lower()
        if q in hay:
            key = (round(r.latitude, 5), round(r.longitude, 5))
            if key not in seen:
                seen.add(key)
                candidates.append(
                    {
                        "latitude": r.latitude,
                        "longitude": r.longitude,
                        "label": f"{r.road_name}, {r.location}, {r.area}",
                        "area": r.area,
                        "source": "Monitored Road Database",
                    }
                )

    for name, lat, lng, label in LOCAL_LANDMARKS:
        if q in name.lower() or q in label.lower() or name.lower() in q:
            key = (round(lat, 5), round(lng, 5))
            if key not in seen:
                seen.add(key)
                candidates.append(
                    {
                        "latitude": lat,
                        "longitude": lng,
                        "label": label,
                        "area": name if name.startswith("Zone") else "Zone A",
                        "source": "Local Landmark Index",
                    }
                )
    return candidates[:8]


def _nominatim_fetch(url: str):
    global _LAST_NOMINATIM_TS
    # Respect Nominatim rate limit (at least 1s between requests)
    now = time.monotonic()
    if now - _LAST_NOMINATIM_TS < 1.0:
        time.sleep(1.0 - (now - _LAST_NOMINATIM_TS))
    _LAST_NOMINATIM_TS = time.monotonic()

    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": Config.NOMINATIM_USER_AGENT,
            "Accept": "application/json",
            "Accept-Language": "en",
        },
    )
    with urllib.request.urlopen(req, timeout=3.5) as resp:
        return json.loads(resp.read().decode("utf-8"))


@maps_bp.route("/api/maps/geocode", methods=["GET"])
def maps_geocode():
    """
    Search exact location/road/area/village/PIN code.
    Returns multiple candidates so the citizen can select the exact location.
    Never sends private citizen PII to public geocoding services.
    """
    q = (request.args.get("q") or "").strip()
    if len(q) < 2:
        return jsonify({"error": "Enter at least 2 characters to search a location.", "candidates": []}), 400

    candidates = _local_candidates(q)

    # Query OpenStreetMap Nominatim when available (only non-PII location query string)
    try:
        encoded = urllib.parse.urlencode({"q": q, "format": "json", "limit": 5, "addressdetails": 1})
        osm_results = _nominatim_fetch(f"https://nominatim.openstreetmap.org/search?{encoded}")
        if isinstance(osm_results, list):
            for item in osm_results:
                addr = item.get("address") or {}
                candidates.append(
                    {
                        "latitude": float(item["lat"]),
                        "longitude": float(item["lon"]),
                        "label": item.get("display_name", q),
                        "area": addr.get("suburb") or addr.get("neighbourhood") or addr.get("city_district") or "",
                        "district": addr.get("state_district") or addr.get("county") or addr.get("city") or "",
                        "state": addr.get("state") or "",
                        "source": "OpenStreetMap Nominatim",
                    }
                )
    except Exception:
        # Graceful degradation if offline or rate-limited
        pass

    return jsonify(
        {
            "query": q,
            "count": len(candidates),
            "candidates": candidates[:8],
            "provider": Config.MAP_PROVIDER,
        }
    ), 200


@maps_bp.route("/api/maps/reverse-geocode", methods=["GET"])
def maps_reverse_geocode():
    """Convert selected latitude/longitude coordinates into a readable address."""
    try:
        lat = float(request.args.get("lat"))
        lng = float(request.args.get("lng"))
    except (TypeError, ValueError):
        return jsonify({"error": "Valid lat and lng query parameters are required."}), 400

    # Try OpenStreetMap Nominatim reverse geocoding
    try:
        encoded = urllib.parse.urlencode({"lat": lat, "lon": lng, "format": "json", "addressdetails": 1})
        data = _nominatim_fetch(f"https://nominatim.openstreetmap.org/reverse?{encoded}")
        if isinstance(data, dict) and data.get("display_name"):
            addr = data.get("address") or {}
            return jsonify(
                {
                    "latitude": lat,
                    "longitude": lng,
                    "address": data["display_name"],
                    "road_name": addr.get("road") or addr.get("pedestrian") or "",
                    "area": addr.get("suburb") or addr.get("neighbourhood") or addr.get("village") or "",
                    "district": addr.get("state_district") or addr.get("county") or addr.get("city") or "",
                    "state": addr.get("state") or "",
                    "source": "OpenStreetMap Nominatim",
                }
            ), 200
    except Exception:
        pass

    # Fallback: nearest monitored road or landmark
    nearest_road = None
    best_dist = float("inf")
    for r in Road.query.all():
        d = math.hypot(r.latitude - lat, r.longitude - lng)
        if d < best_dist:
            best_dist = d
            nearest_road = r

    if nearest_road and best_dist < 0.08:
        return jsonify(
            {
                "latitude": lat,
                "longitude": lng,
                "address": f"Near {nearest_road.road_name}, {nearest_road.location}, {nearest_road.area}",
                "road_name": nearest_road.road_name,
                "area": nearest_road.area,
                "district": "Bengaluru Urban",
                "state": "Karnataka",
                "source": "Nearest Monitored Road Fallback",
            }
        ), 200

    return jsonify(
        {
            "latitude": lat,
            "longitude": lng,
            "address": f"Selected Map Coordinates ({lat:.5f}, {lng:.5f})",
            "road_name": "",
            "area": "Zone A",
            "district": "Bengaluru Urban",
            "state": "Karnataka",
            "source": "Coordinate Fallback",
        }
    ), 200


def _expire_stale_sessions() -> None:
    now = utc_now_naive()
    stale = LocationSharingSession.query.filter(
        LocationSharingSession.sharing_status == "Active",
        LocationSharingSession.expires_at != None,
        LocationSharingSession.expires_at <= now,
    ).all()
    for sess in stale:
        sess.sharing_status = "Expired"
        sess.ended_at = now
    if stale:
        db.session.commit()


@maps_bp.route("/api/location/consent", methods=["POST"])
def location_consent():
    user = _require_citizen()
    if not user:
        return jsonify({"error": "Citizen authentication required."}), 401
    data = request.get_json(silent=True) or {}
    consent = bool(data.get("consent_status", False))
    session["location_consent"] = consent
    log_security_event(
        "LOCATION_CONSENT",
        f"Consent={'Granted' if consent else 'Declined'}",
        "CITIZEN",
        user.username,
        user.user_id,
    )
    return jsonify({"consent_status": consent}), 200


@maps_bp.route("/api/location/share/start", methods=["POST"])
def start_location_sharing():
    user = _require_citizen()
    if not user:
        return jsonify({"error": "Citizen authentication required."}), 401

    _expire_stale_sessions()
    data = request.get_json(silent=True) or {}
    consent = bool(data.get("consent_status", False))
    if not consent:
        return jsonify({"error": "Explicit location sharing consent is required before starting."}), 400

    try:
        lat = float(data.get("latitude"))
        lng = float(data.get("longitude"))
    except (TypeError, ValueError):
        return jsonify({"error": "Initial GPS latitude and longitude are required."}), 400

    accuracy = float(data["accuracy"]) if data.get("accuracy") not in (None, "") else None
    report_id = data.get("report_id")
    linked_report_id = None
    if report_id:
        rep = db.session.get(CitizenReport, int(report_id))
        if rep and rep.user_id == user.user_id:
            linked_report_id = rep.report_id

    now = utc_now_naive()
    # Stop any previous active session for this citizen before starting a new one
    prev_active = LocationSharingSession.query.filter_by(user_id=user.user_id, sharing_status="Active").all()
    for p in prev_active:
        p.sharing_status = "Stopped"
        p.ended_at = now

    expires_at = now + timedelta(minutes=Config.LIVE_LOCATION_TIMEOUT_MINUTES)
    loc_sess = LocationSharingSession(
        user_id=user.user_id,
        report_id=linked_report_id,
        consent_status=True,
        sharing_status="Active",
        started_at=now,
        expires_at=expires_at,
        last_updated_at=now,
        latest_latitude=lat,
        latest_longitude=lng,
        latest_accuracy=accuracy,
    )
    db.session.add(loc_sess)
    db.session.flush()

    # Store only the latest coordinate point (no unnecessary continuous history)
    db.session.add(
        LiveLocation(
            session_id=loc_sess.session_id,
            latitude=lat,
            longitude=lng,
            accuracy=accuracy,
            recorded_at=now,
        )
    )
    db.session.add(
        Notification(
            target_role="ADMIN",
            user_id=user.user_id,
            report_id=linked_report_id,
            title=f"Live Location Sharing Started by {user.full_name}",
            message=(
                f"Citizen {user.full_name} enabled optional live location sharing "
                f"(auto-expires in {Config.LIVE_LOCATION_TIMEOUT_MINUTES} min)."
            ),
        )
    )
    db.session.commit()
    log_security_event("LIVE_LOCATION_START", f"Session #{loc_sess.session_id}", "CITIZEN", user.username, user.user_id)
    return jsonify({"message": "Live location sharing started.", "session": loc_sess.to_dict()}), 201


@maps_bp.route("/api/location/share/update", methods=["POST"])
def update_location_sharing():
    user = _require_citizen()
    if not user:
        return jsonify({"error": "Citizen authentication required."}), 401

    _expire_stale_sessions()
    data = request.get_json(silent=True) or {}
    session_id = data.get("session_id")
    try:
        lat = float(data.get("latitude"))
        lng = float(data.get("longitude"))
    except (TypeError, ValueError):
        return jsonify({"error": "Valid latitude and longitude are required."}), 400
    accuracy = float(data["accuracy"]) if data.get("accuracy") not in (None, "") else None

    if session_id:
        loc_sess = db.session.get(LocationSharingSession, int(session_id))
    else:
        loc_sess = LocationSharingSession.query.filter_by(user_id=user.user_id, sharing_status="Active").first()

    if not loc_sess or loc_sess.user_id != user.user_id:
        return jsonify({"error": "Live location sharing session not found."}), 404
    if loc_sess.sharing_status != "Active" or not loc_sess.consent_status:
        return jsonify(
            {
                "error": f"Location sharing session is {loc_sess.sharing_status} and cannot accept updates.",
                "sharing_status": loc_sess.sharing_status,
                "disabled_reason": loc_sess.disabled_reason or "",
            }
        ), 400

    now = utc_now_naive()
    loc_sess.latest_latitude = lat
    loc_sess.latest_longitude = lng
    loc_sess.latest_accuracy = accuracy
    loc_sess.last_updated_at = now

    # Upsert latest single location point to avoid retaining continuous location history
    latest_pt = LiveLocation.query.filter_by(session_id=loc_sess.session_id).first()
    if latest_pt:
        latest_pt.latitude = lat
        latest_pt.longitude = lng
        latest_pt.accuracy = accuracy
        latest_pt.recorded_at = now
    else:
        db.session.add(
            LiveLocation(
                session_id=loc_sess.session_id,
                latitude=lat,
                longitude=lng,
                accuracy=accuracy,
                recorded_at=now,
            )
        )

    db.session.commit()
    return jsonify({"message": "Live location updated.", "session": loc_sess.to_dict()}), 200


@maps_bp.route("/api/location/share/stop", methods=["POST"])
def stop_location_sharing():
    user = _require_citizen()
    if not user:
        return jsonify({"error": "Citizen authentication required."}), 401

    data = request.get_json(silent=True) or {}
    session_id = data.get("session_id")
    now = utc_now_naive()

    if session_id:
        loc_sess = db.session.get(LocationSharingSession, int(session_id))
        targets = [loc_sess] if loc_sess and loc_sess.user_id == user.user_id else []
    else:
        targets = LocationSharingSession.query.filter_by(user_id=user.user_id, sharing_status="Active").all()

    for s in targets:
        if s.sharing_status == "Active":
            s.sharing_status = "Stopped"
            s.ended_at = now

    db.session.commit()
    log_security_event("LIVE_LOCATION_STOP", "Stopped by citizen", "CITIZEN", user.username, user.user_id)
    return jsonify({"message": "Live location sharing stopped."}), 200


@maps_bp.route("/api/location/share/status", methods=["GET"])
def get_my_location_status():
    user = _require_citizen()
    if not user:
        return jsonify({"error": "Citizen authentication required."}), 401
    _expire_stale_sessions()
    latest = (
        LocationSharingSession.query.filter_by(user_id=user.user_id)
        .order_by(LocationSharingSession.started_at.desc())
        .first()
    )
    return jsonify({"session": latest.to_dict() if latest else None}), 200


# -------------------- ADMIN LIVE LOCATION ENDPOINTS --------------------

@maps_bp.route("/api/admin/location/active", methods=["GET"])
@login_required
def admin_active_locations():
    _expire_stale_sessions()
    active_sessions = (
        LocationSharingSession.query.filter_by(sharing_status="Active", consent_status=True)
        .order_by(LocationSharingSession.last_updated_at.desc())
        .all()
    )
    return jsonify({"active_sessions": [s.to_dict() for s in active_sessions]}), 200


@maps_bp.route("/api/admin/location/sessions", methods=["GET"])
@login_required
def admin_all_location_sessions():
    _expire_stale_sessions()
    sessions_list = LocationSharingSession.query.order_by(LocationSharingSession.started_at.desc()).limit(50).all()
    return jsonify({"sessions": [s.to_dict() for s in sessions_list]}), 200


@maps_bp.route("/api/admin/location/sessions/<int:session_id>/disable", methods=["POST"])
@login_required
def admin_disable_location_session(session_id):
    loc_sess = db.session.get(LocationSharingSession, session_id)
    if not loc_sess:
        return jsonify({"error": "Location sharing session not found."}), 404

    data = request.get_json(silent=True) or {}
    reason = (data.get("reason") or "Disabled by administrator for operational/privacy review.").strip()
    now = utc_now_naive()

    loc_sess.sharing_status = "Disabled by Admin"
    loc_sess.ended_at = now
    loc_sess.disabled_reason = reason

    db.session.add(
        Notification(
            user_id=loc_sess.user_id,
            target_role="CITIZEN",
            report_id=loc_sess.report_id,
            title="Live Location Sharing Disabled by Admin",
            message=f"An administrator ended your live location sharing session #{loc_sess.session_id}. Reason: {reason}",
        )
    )
    db.session.commit()

    log_admin_audit(
        session.get("admin_id"),
        "DISABLE_LIVE_LOCATION",
        "location_sharing_sessions",
        session_id,
        f"Disabled live sharing for user #{loc_sess.user_id}: {reason}",
    )
    return jsonify({"message": "Live location sharing session disabled.", "session": loc_sess.to_dict()}), 200
