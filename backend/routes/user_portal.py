import json
import os
import secrets
import smtplib
from datetime import timedelta
from email.message import EmailMessage
from functools import wraps

from flask import Blueprint, current_app, jsonify, request, send_from_directory, session

from config import Config
from database.db import db
from database.models import (
    CitizenReport,
    EmailOTP,
    MaintenanceProof,
    Notification,
    ReportUpdate,
    Road,
    Schedule,
    Traffic,
    User,
    utc_now,
)
from routes.auth import login_required
from routes.maps_location import _local_candidates
from services.security import (
    check_login_lockout,
    ensure_csrf_token,
    hash_password,
    log_admin_audit,
    log_security_event,
    record_login_attempt,
    sanitize_text,
    utc_now_naive,
    validate_and_save_image,
    validate_mobile_number,
    validate_password_strength,
    verify_password,
)

user_portal_bp = Blueprint("user_portal", __name__)

VALID_SEVERITIES = {"Low", "Medium", "High", "Critical"}
VALID_REPORT_STATUSES = {
    "Pending",
    "Submitted",
    "Under Review",
    "Verified",
    "Scheduled",
    "In Progress",
    "Completed",
    "Rejected",
}

PROBLEM_TYPES = {
    "Pothole",
    "Pothole & Surface Damage",
    "Damaged Road",
    "Broken Road",
    "Waterlogging",
    "Drainage & Flooding",
    "Road Cracks",
    "Structural Crack",
    "Damaged Footpath",
    "Drainage Problem",
    "Traffic Bottleneck",
    "Streetlight / Signage",
    "Other",
}


def user_required(f):
    """Decorator protecting citizen user portal endpoints with strict role check."""
    @wraps(f)
    def decorated(*args, **kwargs):
        uid = session.get("user_id")
        role = session.get("auth_role")
        if not uid or role not in ("CITIZEN", None):
            return jsonify({"error": "Citizen login required. Please sign in to the Citizen Portal."}), 401
        user = db.session.get(User, uid)
        if not user or not user.is_active or user.account_status != "Active":
            session.pop("user_id", None)
            session.pop("user_username", None)
            if session.get("auth_role") == "CITIZEN":
                session.pop("auth_role", None)
            return jsonify({"error": "Citizen account is inactive or suspended."}), 401
        return f(*args, **kwargs)

    return decorated


@user_portal_bp.route("/api/public/map-overview", methods=["GET"])
def public_map_overview():
    """Public non-PII live road status and anonymized issue pins for login page map previews."""
    roads = Road.query.filter_by(is_archived=False).order_by(Road.road_id.asc()).all()
    reports = CitizenReport.query.filter_by(is_archived=False).order_by(CitizenReport.created_at.desc()).all()

    road_pins = [
        {
            "road_id": r.road_id,
            "road_name": r.road_name,
            "location": r.location,
            "area": r.area,
            "road_condition": r.road_condition,
            "traffic_level": r.traffic_level,
            "maintenance_status": r.maintenance_status,
            "emergency_route": r.emergency_route,
            "latitude": r.latitude,
            "longitude": r.longitude,
        }
        for r in roads
    ]

    report_pins = [
        {
            "report_id": rep.report_id,
            "complaint_id": rep.complaint_id or f"CMP-2026-{rep.report_id:04d}",
            "title": rep.title,
            "issue_type": rep.issue_type,
            "severity": rep.severity,
            "priority": rep.priority,
            "status": rep.status,
            "location_name": rep.location_name,
            "latitude": rep.latitude,
            "longitude": rep.longitude,
        }
        for rep in reports
    ]

    return jsonify({"roads": road_pins, "reports": report_pins}), 200


# -------------------- CITIZEN AUTHENTICATION & REGISTRATION --------------------

def _send_email_otp(recipient_email: str, full_name: str, otp_code: str):
    """
    Send 6-digit registration OTP via configured SMTP server.
    Returns (sent_via_smtp: bool, error_message: str | None).
    """
    if not (Config.SMTP_HOST and Config.SMTP_USER and Config.SMTP_PASSWORD):
        return False, None
    try:
        msg = EmailMessage()
        msg["Subject"] = "QuantumRoad AI - Email Verification OTP"
        msg["From"] = Config.SMTP_FROM_EMAIL
        msg["To"] = recipient_email
        greet = full_name or "Citizen"
        msg.set_content(
            f"Hello {greet},\n\n"
            f"Your Email Verification OTP for QuantumRoad AI Citizen Registration is: {otp_code}\n\n"
            f"This OTP expires in {Config.OTP_EXPIRE_MINUTES} minutes. Do not share it with anyone.\n"
        )
        with smtplib.SMTP(Config.SMTP_HOST, Config.SMTP_PORT, timeout=10) as server:
            if Config.SMTP_USE_TLS:
                server.starttls()
            server.login(Config.SMTP_USER, Config.SMTP_PASSWORD)
            server.send_message(msg)
        return True, None
    except Exception as exc:
        return False, str(exc)


@user_portal_bp.route("/api/citizen/register/send-otp", methods=["POST"])
@user_portal_bp.route("/api/user/register/send-otp", methods=["POST"])
def send_registration_otp():
    data = request.get_json(silent=True) or {}
    email = sanitize_text(data.get("email") or "", 150).lower()
    full_name = sanitize_text(data.get("full_name") or "", 120)

    if not email or "@" not in email or "." not in email.split("@")[-1]:
        return jsonify({"error": "Please enter a valid email address before requesting an OTP."}), 400
    if User.query.filter_by(email=email).first():
        return jsonify({"error": f"Email '{email}' is already registered. Please log in instead."}), 400

    # Invalidate earlier unused registration OTPs for this email
    EmailOTP.query.filter_by(email=email, purpose="CITIZEN_REGISTER", is_used=False).update({"is_used": True})

    otp_code = f"{secrets.randbelow(900000) + 100000}"
    otp_rec = EmailOTP(
        email=email,
        purpose="CITIZEN_REGISTER",
        otp_hash=hash_password(otp_code),
        expires_at=utc_now_naive() + timedelta(minutes=Config.OTP_EXPIRE_MINUTES),
        attempts=0,
        is_used=False,
    )
    db.session.add(otp_rec)
    db.session.commit()

    sent_smtp, smtp_err = _send_email_otp(email, full_name, otp_code)
    log_security_event("CITIZEN_REGISTER_OTP", "Sent" if sent_smtp else "Academic Preview", "CITIZEN", email)

    if sent_smtp:
        return jsonify(
            {
                "message": f"A 6-digit verification OTP was sent to {email}. It expires in {Config.OTP_EXPIRE_MINUTES} minutes.",
                "delivery_mode": "smtp",
                "expires_in_minutes": Config.OTP_EXPIRE_MINUTES,
            }
        ), 200

    if smtp_err:
        return jsonify(
            {
                "error": f"Unable to send OTP email via configured SMTP server: {smtp_err}",
            }
        ), 500

    return jsonify(
        {
            "message": f"Email OTP generated for {email} (SMTP mail server not configured — use the verification OTP shown below).",
            "delivery_mode": "academic_preview",
            "preview_otp": otp_code,
            "expires_in_minutes": Config.OTP_EXPIRE_MINUTES,
        }
    ), 200


def _do_citizen_register():
    data = request.get_json(silent=True) or {}
    full_name = sanitize_text(data.get("full_name") or "", 120)
    email = sanitize_text(data.get("email") or "", 150).lower()
    phone = sanitize_text(data.get("phone") or "", 40)
    password = data.get("password") or ""
    confirm_password = data.get("confirm_password")
    otp_code = sanitize_text(data.get("otp") or data.get("otp_code") or "", 12)
    username = sanitize_text(data.get("username") or "", 80)

    if not full_name:
        return jsonify({"error": "Full name is required."}), 400
    if not email or "@" not in email or "." not in email.split("@")[-1]:
        return jsonify({"error": "Please enter a valid email address."}), 400
    if phone and not validate_mobile_number(phone):
        return jsonify({"error": "Please enter a valid 10 to 15 digit mobile number."}), 400
    if not otp_code:
        return jsonify({"error": "Email OTP is required. Click 'Send Email OTP' and enter the 6-digit code."}), 400
    if confirm_password is not None and password != confirm_password:
        return jsonify({"error": "Passwords do not match."}), 400

    pwd_err = validate_password_strength(password, require_strong=False)
    if pwd_err:
        return jsonify({"error": pwd_err}), 400

    otp_rec = (
        EmailOTP.query.filter_by(email=email, purpose="CITIZEN_REGISTER", is_used=False)
        .order_by(EmailOTP.otp_id.desc())
        .first()
    )
    if not otp_rec or otp_rec.expires_at < utc_now_naive():
        return jsonify({"error": "Email OTP is missing or expired. Please request a new OTP."}), 400
    if otp_rec.attempts >= 5:
        otp_rec.is_used = True
        db.session.commit()
        return jsonify({"error": "Too many incorrect OTP attempts. Please request a new Email OTP."}), 429
    if not verify_password(otp_rec.otp_hash, otp_code):
        otp_rec.attempts += 1
        db.session.commit()
        return jsonify({"error": "Invalid Email OTP. Please check your 6-digit verification code."}), 400

    # Auto-derive a unique username from email if registration only supplies email/phone
    if not username:
        base_u = email.split("@")[0].replace(".", "_").replace("+", "_")[:40]
        if len(base_u) < 3:
            base_u = f"citizen_{base_u}"
        candidate = base_u
        suffix = 1
        while User.query.filter_by(username=candidate).first():
            candidate = f"{base_u}_{suffix}"
            suffix += 1
        username = candidate
    elif len(username) < 3:
        return jsonify({"error": "Username must be at least 3 characters long."}), 400

    if User.query.filter_by(username=username).first():
        return jsonify({"error": f"Username '{username}' is already registered."}), 400
    if User.query.filter_by(email=email).first():
        return jsonify({"error": f"Email '{email}' is already registered."}), 400

    otp_rec.is_used = True

    # Role is strictly enforced server-side; client cannot supply 'role'
    user = User(
        username=username,
        email=email,
        full_name=full_name,
        phone=phone,
        role="CITIZEN",
        account_status="Active",
        is_active=True,
    )
    user.set_password(password)
    db.session.add(user)
    db.session.commit()

    log_security_event("CITIZEN_REGISTER", "Success", "CITIZEN", email, user.user_id)
    return jsonify(
        {
            "message": "Registration successful. You can now sign in to the Citizen Portal.",
            "user": user.to_dict(),
        }
    ), 201


def _do_citizen_login():
    data = request.get_json(silent=True) or {}
    identifier = sanitize_text(data.get("username") or data.get("email") or "", 150)
    password = data.get("password") or ""

    if not identifier or not password:
        return jsonify({"error": "Email/username and password are required."}), 400

    locked, rem = check_login_lockout("CITIZEN", identifier)
    if locked:
        log_security_event("CITIZEN_LOGIN", "Blocked (Rate Limit)", "CITIZEN", identifier)
        return jsonify(
            {"error": f"Too many failed login attempts. Try again in {max(1, rem // 60 + 1)} minute(s)."}
        ), 429

    user = User.query.filter(
        db.or_(User.username == identifier, User.email == identifier.lower())
    ).first()

    if not user or not user.check_password(password):
        record_login_attempt("CITIZEN", identifier, success=False)
        log_security_event("CITIZEN_LOGIN", "Failed (Invalid Credentials)", "CITIZEN", identifier)
        return jsonify({"error": "Invalid email/username or password."}), 401

    if not user.is_active or user.account_status != "Active":
        log_security_event("CITIZEN_LOGIN", "Blocked (Disabled Account)", "CITIZEN", identifier, user.user_id)
        return jsonify({"error": "Your citizen account has been deactivated by an administrator."}), 403

    record_login_attempt("CITIZEN", identifier, success=True)
    user.last_login_at = utc_now()
    db.session.commit()

    session.permanent = True
    session["user_id"] = user.user_id
    session["user_username"] = user.username
    session["auth_role"] = "CITIZEN"
    csrf_token = ensure_csrf_token()
    log_security_event("CITIZEN_LOGIN", "Success", "CITIZEN", user.username, user.user_id)

    return jsonify(
        {
            "message": "Citizen login successful.",
            "authenticated": True,
            "role": "CITIZEN",
            "csrf_token": csrf_token,
            "user": user.to_dict(),
        }
    ), 200


@user_portal_bp.route("/api/user/register", methods=["POST"])
@user_portal_bp.route("/api/citizen/register", methods=["POST"])
def user_register():
    return _do_citizen_register()


@user_portal_bp.route("/api/user/login", methods=["POST"])
@user_portal_bp.route("/api/citizen/login", methods=["POST"])
def user_login():
    return _do_citizen_login()


@user_portal_bp.route("/api/user/logout", methods=["POST"])
@user_portal_bp.route("/api/citizen/logout", methods=["POST"])
def user_logout():
    uid = session.get("user_id")
    uname = session.get("user_username", "")
    if uid:
        log_security_event("CITIZEN_LOGOUT", "Success", "CITIZEN", uname, uid)
    session.pop("user_id", None)
    session.pop("user_username", None)
    if session.get("auth_role") == "CITIZEN":
        session.pop("auth_role", None)
    return jsonify({"message": "Logged out successfully.", "authenticated": False}), 200


@user_portal_bp.route("/api/user/session", methods=["GET"])
@user_portal_bp.route("/api/citizen/session", methods=["GET"])
def user_session():
    uid = session.get("user_id")
    if not uid or session.get("auth_role") not in ("CITIZEN", None):
        return jsonify({"authenticated": False, "user": None}), 200
    user = db.session.get(User, uid)
    if not user or not user.is_active or user.account_status != "Active":
        session.pop("user_id", None)
        session.pop("user_username", None)
        return jsonify({"authenticated": False, "user": None}), 200
    return jsonify(
        {
            "authenticated": True,
            "role": "CITIZEN",
            "csrf_token": ensure_csrf_token(),
            "user": user.to_dict(),
        }
    ), 200


@user_portal_bp.route("/api/citizen/password-reset/request", methods=["POST"])
def request_citizen_password_reset():
    data = request.get_json(silent=True) or {}
    email = sanitize_text(data.get("email") or "", 150).lower()
    phone = sanitize_text(data.get("phone") or "", 40)
    if not email or not phone:
        return jsonify({"error": "Registered email address and mobile number are required for verification."}), 400

    user = User.query.filter_by(email=email).first()
    # Verify phone digits match registered mobile before issuing reset token
    if not user or not user.phone or "".join(filter(str.isdigit, user.phone))[-10:] != "".join(filter(str.isdigit, phone))[-10:]:
        log_security_event("PASSWORD_RESET_REQUEST", "Failed (Verification Mismatch)", "CITIZEN", email)
        return jsonify({"error": "Email and registered mobile number do not match our records."}), 400

    raw_token = secrets.token_hex(4).upper()
    user.reset_token_hash = hash_password(raw_token)
    user.reset_token_expires_at = utc_now_naive() + timedelta(minutes=15)
    db.session.commit()

    log_security_event("PASSWORD_RESET_REQUEST", "Token Issued", "CITIZEN", user.username, user.user_id)
    return jsonify(
        {
            "message": "Verification succeeded. Use this 8-character security code within 15 minutes to reset your password.",
            "verification_code": raw_token,
            "expires_in_minutes": 15,
        }
    ), 200


@user_portal_bp.route("/api/citizen/password-reset/confirm", methods=["POST"])
def confirm_citizen_password_reset():
    data = request.get_json(silent=True) or {}
    email = sanitize_text(data.get("email") or "", 150).lower()
    code = (data.get("verification_code") or "").strip().upper()
    new_password = data.get("new_password") or ""

    pwd_err = validate_password_strength(new_password, require_strong=False)
    if pwd_err:
        return jsonify({"error": pwd_err}), 400

    user = User.query.filter_by(email=email).first()
    if (
        not user
        or not user.reset_token_hash
        or not user.reset_token_expires_at
        or user.reset_token_expires_at < utc_now_naive()
        or not verify_password(user.reset_token_hash, code)
    ):
        log_security_event("PASSWORD_RESET_CONFIRM", "Failed (Invalid/Expired Code)", "CITIZEN", email)
        return jsonify({"error": "Invalid or expired verification code."}), 400

    user.set_password(new_password)
    user.reset_token_hash = None
    user.reset_token_expires_at = None
    db.session.commit()
    log_security_event("PASSWORD_RESET_CONFIRM", "Success", "CITIZEN", user.username, user.user_id)
    return jsonify({"message": "Password reset successfully. You may now sign in."}), 200


# -------------------- CITIZEN DASHBOARD, PROFILE & NOTIFICATIONS --------------------

@user_portal_bp.route("/api/citizen/dashboard", methods=["GET"])
@user_required
def citizen_dashboard():
    uid = session["user_id"]
    reports = (
        CitizenReport.query.filter_by(user_id=uid, is_archived=False)
        .order_by(CitizenReport.created_at.desc())
        .all()
    )
    notifs = (
        Notification.query.filter_by(user_id=uid, target_role="CITIZEN")
        .order_by(Notification.created_at.desc())
        .limit(12)
        .all()
    )

    stats = {
        "total_reports": len(reports),
        "pending_reports": sum(1 for r in reports if r.status in ("Pending", "Submitted")),
        "under_review": sum(1 for r in reports if r.status == "Under Review"),
        "verified_reports": sum(1 for r in reports if r.status == "Verified"),
        "scheduled_repairs": sum(1 for r in reports if r.status in ("Scheduled", "In Progress")),
        "completed_reports": sum(1 for r in reports if r.status == "Completed"),
    }

    return jsonify(
        {
            "stats": stats,
            "recent_reports": [r.to_dict(include_details=True) for r in reports[:8]],
            "notifications": [n.to_dict() for n in notifs],
        }
    ), 200


@user_portal_bp.route("/api/citizen/notifications", methods=["GET"])
@user_required
def citizen_notifications():
    uid = session["user_id"]
    notifs = (
        Notification.query.filter_by(user_id=uid, target_role="CITIZEN")
        .order_by(Notification.created_at.desc())
        .limit(50)
        .all()
    )
    return jsonify({"notifications": [n.to_dict() for n in notifs]}), 200


@user_portal_bp.route("/api/citizen/notifications/<int:notification_id>/read", methods=["PUT"])
@user_required
def mark_notification_read(notification_id):
    uid = session["user_id"]
    notif = db.session.get(Notification, notification_id)
    if not notif or notif.user_id != uid:
        return jsonify({"error": "Notification not found."}), 404
    notif.is_read = True
    db.session.commit()
    return jsonify({"message": "Notification marked as read."}), 200


@user_portal_bp.route("/api/user/profile", methods=["GET"])
@user_portal_bp.route("/api/citizen/profile", methods=["GET"])
@user_required
def get_user_profile():
    user = db.session.get(User, session["user_id"])
    return jsonify({"profile": user.to_dict()}), 200


@user_portal_bp.route("/api/user/profile", methods=["PUT"])
@user_portal_bp.route("/api/citizen/profile", methods=["PUT"])
@user_required
def update_user_profile():
    user = db.session.get(User, session["user_id"])
    data = request.get_json(silent=True) or {}

    if "username" in data:
        new_username = sanitize_text(data.get("username") or "", 80)
        if len(new_username) < 3:
            return jsonify({"error": "Username must be at least 3 characters long."}), 400
        if new_username != user.username:
            if User.query.filter_by(username=new_username).first():
                return jsonify({"error": f"Username '{new_username}' is already taken."}), 400
            user.username = new_username
            session["user_username"] = new_username

    if "full_name" in data:
        full_name = sanitize_text(data.get("full_name") or "", 120)
        if not full_name:
            return jsonify({"error": "Full name is required."}), 400
        user.full_name = full_name

    if "email" in data:
        email = sanitize_text(data.get("email") or "", 150).lower()
        if not email or "@" not in email or "." not in email.split("@")[-1]:
            return jsonify({"error": "Please enter a valid email address."}), 400
        if email != user.email and User.query.filter_by(email=email).first():
            return jsonify({"error": f"Email '{email}' is already registered."}), 400
        user.email = email

    if "phone" in data:
        phone = sanitize_text(data.get("phone") or "", 40)
        if phone and not validate_mobile_number(phone):
            return jsonify({"error": "Please enter a valid mobile number."}), 400
        user.phone = phone
    if "address" in data:
        user.address = sanitize_text(data.get("address") or "", 250)
    if "bio" in data:
        user.bio = sanitize_text(data.get("bio") or "", 500)

    # Explicitly ignore role/account_status changes from citizen requests
    db.session.commit()
    return jsonify({"message": "User profile updated successfully.", "profile": user.to_dict()}), 200


@user_portal_bp.route("/api/user/change-password", methods=["POST"])
@user_portal_bp.route("/api/citizen/change-password", methods=["POST"])
@user_required
def change_user_password():
    data = request.get_json(silent=True) or {}
    current_password = data.get("current_password") or ""
    new_password = data.get("new_password") or ""

    pwd_err = validate_password_strength(new_password, require_strong=False)
    if pwd_err:
        return jsonify({"error": pwd_err}), 400

    user = db.session.get(User, session["user_id"])
    if not user or not user.check_password(current_password):
        log_security_event("CITIZEN_PASSWORD_CHANGE", "Failed", "CITIZEN", session.get("user_username", ""), session.get("user_id"))
        return jsonify({"error": "Current password is incorrect."}), 400

    user.set_password(new_password)
    db.session.commit()
    log_security_event("CITIZEN_PASSWORD_CHANGE", "Success", "CITIZEN", user.username, user.user_id)
    return jsonify({"message": "Password updated successfully."}), 200


@user_portal_bp.route("/api/geocode/local", methods=["GET"])
def geocode_local():
    """Backward-compatible local geocoding endpoint."""
    q = (request.args.get("q") or "").strip()
    if len(q) < 2:
        return jsonify({"found": False, "error": "Enter at least 2 characters to locate."}), 400
    cands = _local_candidates(q)
    if cands:
        top = cands[0]
        return jsonify(
            {
                "found": True,
                "latitude": top["latitude"],
                "longitude": top["longitude"],
                "label": top["label"],
                "area": top.get("area", "Zone A"),
                "source": top["source"],
                "candidates": cands,
            }
        ), 200
    return jsonify({"found": False, "message": "No local landmark matched.", "candidates": []}), 200


# -------------------- CITIZEN MAP & COMPLAINT REPORTS --------------------

@user_portal_bp.route("/api/user/map-data", methods=["GET"])
@user_portal_bp.route("/api/citizen/map-data", methods=["GET"])
@user_required
def user_map_data():
    uid = session["user_id"]
    roads = Road.query.filter_by(is_archived=False).order_by(Road.road_id.asc()).all()
    schedules = Schedule.query.filter(
        Schedule.schedule_status.in_(["Approved", "In Progress", "Recommended"]),
        Schedule.is_archived == False,
    ).all()
    sched_by_road = {s.road_id: s.to_dict() for s in schedules}

    road_list = []
    for r in roads:
        d = r.to_dict()
        d["active_schedule"] = sched_by_road.get(r.road_id)
        road_list.append(d)

    all_reports = CitizenReport.query.filter_by(is_archived=False).order_by(CitizenReport.created_at.desc()).all()
    my_reports = [rep.to_dict(include_details=True) for rep in all_reports if rep.user_id == uid]
    community_pins = [
        {
            "report_id": rep.report_id,
            "complaint_id": rep.complaint_id or f"CMP-2026-{rep.report_id:04d}",
            "title": rep.title,
            "road_name": rep.road_name or rep.location_name,
            "location_name": rep.location_name,
            "area": rep.area,
            "issue_type": rep.issue_type,
            "severity": rep.severity,
            "priority": rep.priority,
            "status": rep.status,
            "latitude": rep.latitude,
            "longitude": rep.longitude,
            "is_mine": rep.user_id == uid,
            "created_at": rep.created_at.isoformat() if rep.created_at else None,
        }
        for rep in all_reports
    ]

    return jsonify(
        {
            "roads": road_list,
            "community_reports": community_pins,
            "my_reports": my_reports,
        }
    ), 200


@user_portal_bp.route("/api/user/reports", methods=["GET"])
@user_portal_bp.route("/api/citizen/reports", methods=["GET"])
@user_required
def list_my_reports():
    uid = session["user_id"]
    reports = (
        CitizenReport.query.filter_by(user_id=uid, is_archived=False)
        .order_by(CitizenReport.created_at.desc())
        .all()
    )
    return jsonify({"reports": [r.to_dict(include_details=True) for r in reports]}), 200


@user_portal_bp.route("/api/citizen/reports/<int:report_id>", methods=["GET"])
@user_required
def get_my_report_detail(report_id):
    uid = session["user_id"]
    rep = db.session.get(CitizenReport, report_id)
    if not rep or rep.is_archived:
        return jsonify({"error": "Complaint report not found."}), 404
    if rep.user_id != uid:
        return jsonify({"error": "Forbidden: You can only view your own complaints."}), 403
    return jsonify({"report": rep.to_dict(include_details=True)}), 200


@user_portal_bp.route("/api/user/reports", methods=["POST"])
@user_portal_bp.route("/api/citizen/reports", methods=["POST"])
@user_required
def submit_user_report():
    uid = session["user_id"]
    user = db.session.get(User, uid)

    if request.content_type and "multipart/form-data" in request.content_type:
        form = request.form
        road_name = sanitize_text(form.get("road_name") or "", 150)
        title = sanitize_text(form.get("title") or "", 150)
        location_name = sanitize_text(form.get("location_name") or form.get("address") or road_name, 150)
        area = sanitize_text(form.get("area") or "Zone A", 100)
        district = sanitize_text(form.get("district") or "Bengaluru Urban", 100)
        state = sanitize_text(form.get("state") or "Karnataka", 100)
        address = sanitize_text(form.get("address") or location_name, 255)
        issue_type = sanitize_text(form.get("problem_type") or form.get("issue_type") or "Pothole", 60)
        severity = form.get("severity", "Medium")
        description = sanitize_text(form.get("description") or "", 2000)
        remarks = sanitize_text(form.get("remarks") or "", 500)
        road_id = form.get("road_id")
        lat_raw = form.get("latitude", 12.9716)
        lng_raw = form.get("longitude", 77.5946)
        uploaded_files = request.files.getlist("photos")
    else:
        data = request.get_json(silent=True) or {}
        road_name = sanitize_text(data.get("road_name") or "", 150)
        title = sanitize_text(data.get("title") or "", 150)
        location_name = sanitize_text(data.get("location_name") or data.get("address") or road_name, 150)
        area = sanitize_text(data.get("area") or "Zone A", 100)
        district = sanitize_text(data.get("district") or "Bengaluru Urban", 100)
        state = sanitize_text(data.get("state") or "Karnataka", 100)
        address = sanitize_text(data.get("address") or location_name, 255)
        issue_type = sanitize_text(data.get("problem_type") or data.get("issue_type") or "Pothole", 60)
        severity = data.get("severity", "Medium")
        description = sanitize_text(data.get("description") or "", 2000)
        remarks = sanitize_text(data.get("remarks") or "", 500)
        road_id = data.get("road_id")
        lat_raw = data.get("latitude", 12.9716)
        lng_raw = data.get("longitude", 77.5946)
        uploaded_files = []

    if not road_name and location_name:
        road_name = location_name
    if not title:
        title = f"{issue_type} on {road_name}"[:150]
    if not title or not location_name or not description:
        return jsonify({"error": "Road name/location and problem description are required."}), 400
    if severity not in VALID_SEVERITIES:
        return jsonify({"error": "Severity must be Low, Medium, High, or Critical."}), 400

    try:
        latitude = float(lat_raw)
        longitude = float(lng_raw)
        if latitude < -90 or latitude > 90 or longitude < -180 or longitude > 180:
            raise ValueError("Out of range")
    except (TypeError, ValueError):
        return jsonify({"error": "Latitude and longitude must be valid GPS coordinates."}), 400

    if len(uploaded_files) > 5:
        return jsonify({"error": "You can upload a maximum of 5 photographs per complaint."}), 400

    saved_photos = []
    upload_dir = current_app.config.get("COMPLAINT_UPLOAD_DIR", Config.COMPLAINT_UPLOAD_DIR)
    for file_obj in uploaded_files:
        if file_obj and file_obj.filename:
            fname, err = validate_and_save_image(file_obj, upload_dir, prefix="cmp")
            if err:
                return jsonify({"error": err}), 400
            saved_photos.append(fname)

    if request.content_type and "multipart/form-data" in request.content_type and not saved_photos:
        return jsonify({"error": "Please upload at least one photograph of the damaged road."}), 400

    linked_road_id = None
    if road_id not in (None, "", 0, "0"):
        road = db.session.get(Road, int(road_id))
        if road:
            linked_road_id = road.road_id

    prio_map = {"Critical": "Emergency", "High": "High", "Medium": "Medium", "Low": "Low"}
    priority = prio_map.get(severity, "Medium")

    report = CitizenReport(
        user_id=uid,
        road_id=linked_road_id,
        road_name=road_name,
        title=title,
        location_name=location_name,
        area=area,
        district=district,
        state=state,
        address=address,
        issue_type=issue_type,
        severity=severity,
        priority=priority,
        description=description,
        remarks=remarks,
        photo_paths=json.dumps(saved_photos) if saved_photos else None,
        latitude=latitude,
        longitude=longitude,
        status="Pending",
    )
    db.session.add(report)
    db.session.flush()
    report.complaint_id = f"CMP-2026-{report.report_id:04d}"

    db.session.add(
        ReportUpdate(
            report_id=report.report_id,
            status="Pending",
            remarks="Complaint submitted by citizen and awaiting authority verification.",
            updated_by=user.full_name,
        )
    )
    db.session.add(
        Notification(
            user_id=uid,
            report_id=report.report_id,
            target_role="CITIZEN",
            title=f"Complaint {report.complaint_id} Submitted",
            message=f"Your complaint for {report.road_name} has been received with status Pending.",
        )
    )
    db.session.add(
        Notification(
            user_id=uid,
            report_id=report.report_id,
            target_role="ADMIN",
            title=(
                f"Emergency Complaint {report.complaint_id}"
                if priority == "Emergency"
                else f"New Citizen Complaint {report.complaint_id}"
            ),
            message=f"{user.full_name} reported {report.issue_type} at {report.location_name} ({report.severity}).",
        )
    )
    db.session.commit()

    return jsonify(
        {
            "message": f"Complaint {report.complaint_id} submitted successfully.",
            "report": report.to_dict(include_details=True),
        }
    ), 201


# -------------------- SECURE AUTHENTICATED IMAGE FILE SERVING --------------------

@user_portal_bp.route("/api/uploads/<category>/<path:filename>", methods=["GET"])
def serve_uploaded_photo(category, filename):
    """Serve complaint or completion proof photos strictly to authorized roles."""
    if category not in ("complaints", "proofs"):
        return jsonify({"error": "Invalid file category."}), 404
    safe_name = os.path.basename(filename)
    if safe_name != filename:
        return jsonify({"error": "Invalid filename."}), 400

    auth_role = session.get("auth_role")
    if auth_role == "ADMIN" and session.get("admin_id"):
        pass
    elif auth_role == "CITIZEN" and session.get("user_id"):
        uid = session["user_id"]
        if category == "complaints":
            owns = CitizenReport.query.filter(
                CitizenReport.user_id == uid,
                CitizenReport.photo_paths.contains(safe_name),
            ).first()
            if not owns:
                return jsonify({"error": "Forbidden."}), 403
        else:
            proof = MaintenanceProof.query.filter_by(photo_path=safe_name).first()
            if not proof or not proof.report or proof.report.user_id != uid:
                return jsonify({"error": "Forbidden."}), 403
    elif auth_role == "MAINTENANCE_TEAM" and session.get("team_id"):
        tid = session["team_id"]
        if category == "complaints":
            assigned = CitizenReport.query.filter(
                CitizenReport.assigned_team_id == tid,
                CitizenReport.photo_paths.contains(safe_name),
            ).first()
            if not assigned:
                return jsonify({"error": "Forbidden."}), 403
        else:
            proof = MaintenanceProof.query.filter_by(photo_path=safe_name, team_id=tid).first()
            if not proof:
                return jsonify({"error": "Forbidden."}), 403
    else:
        return jsonify({"error": "Authentication required to access uploaded photographs."}), 401

    target_dir = (
        current_app.config.get("COMPLAINT_UPLOAD_DIR", Config.COMPLAINT_UPLOAD_DIR)
        if category == "complaints"
        else current_app.config.get("PROOF_UPLOAD_DIR", Config.PROOF_UPLOAD_DIR)
    )
    return send_from_directory(target_dir, safe_name)


# -------------------- LEGACY ADMIN USER-REPORT VISIBILITY ENDPOINTS --------------------

@user_portal_bp.route("/api/admin/users", methods=["GET"])
@login_required
def admin_list_users():
    users = User.query.order_by(User.created_at.desc()).all()
    reports = CitizenReport.query.filter_by(is_archived=False).all()
    return jsonify(
        {
            "users": [u.to_dict() for u in users],
            "summary": {
                "total_users": len(users),
                "active_users": sum(1 for u in users if u.is_active),
                "logged_in_users": sum(1 for u in users if u.last_login_at is not None),
                "total_reports": len(reports),
                "open_reports": sum(1 for r in reports if r.status in ("Pending", "Submitted", "Under Review")),
            },
        }
    ), 200


@user_portal_bp.route("/api/admin/users/<int:user_id>", methods=["PUT"])
@login_required
def admin_update_user(user_id):
    user = db.session.get(User, user_id)
    if not user:
        return jsonify({"error": f"User #{user_id} not found."}), 404
    data = request.get_json(silent=True) or {}
    if "is_active" in data:
        user.is_active = bool(data["is_active"])
        user.account_status = "Active" if user.is_active else "Suspended"
    db.session.commit()
    log_admin_audit(
        session.get("admin_id"),
        "UPDATE_CITIZEN_STATUS",
        "users",
        user.user_id,
        f"Set citizen {user.username} active={user.is_active}.",
    )
    return jsonify({"message": "User status updated.", "user": user.to_dict()}), 200


@user_portal_bp.route("/api/admin/user-reports", methods=["GET"])
@login_required
def admin_list_user_reports():
    status_filter = (request.args.get("status") or "").strip()
    severity_filter = (request.args.get("severity") or "").strip()

    query = CitizenReport.query.filter_by(is_archived=False)
    if status_filter:
        query = query.filter(CitizenReport.status == status_filter)
    if severity_filter:
        query = query.filter(CitizenReport.severity == severity_filter)

    reports = query.order_by(CitizenReport.created_at.desc()).all()
    roads = Road.query.filter_by(is_archived=False).order_by(Road.road_id.asc()).all()

    return jsonify(
        {
            "reports": [r.to_dict(include_details=True) for r in reports],
            "roads": [rd.to_dict() for rd in roads],
        }
    ), 200


@user_portal_bp.route("/api/admin/user-reports/<int:report_id>", methods=["PUT"])
@login_required
def admin_update_user_report(report_id):
    report = db.session.get(CitizenReport, report_id)
    if not report:
        return jsonify({"error": f"Citizen report #{report_id} not found."}), 404

    data = request.get_json(silent=True) or {}
    if "status" in data:
        if data["status"] not in VALID_REPORT_STATUSES:
            return jsonify({"error": "Invalid report status."}), 400
        report.status = data["status"]
    if "admin_notes" in data:
        report.admin_notes = sanitize_text(data.get("admin_notes") or "", 500)

    created_road = None
    if data.get("promote_to_road"):
        if report.road_id:
            existing_road = db.session.get(Road, report.road_id)
            if existing_road:
                created_road = existing_road.to_dict()
        if not created_road:
            cond_map = {"Low": "Moderate", "Medium": "Poor", "High": "Poor", "Critical": "Critical"}
            prio_map = {"Low": "Low", "Medium": "Medium", "High": "High", "Critical": "Emergency"}
            new_road = Road(
                road_name=(report.road_name or report.title)[:140],
                location=report.location_name,
                area=report.area,
                road_condition=cond_map.get(report.severity, "Poor"),
                traffic_level="High" if report.severity in ("High", "Critical") else "Medium",
                priority=prio_map.get(report.severity, "High"),
                repair_cost=float(data.get("repair_cost", 65000)),
                repair_duration=int(data.get("repair_duration", 4)),
                preferred_team="Team Alpha",
                emergency_route=(report.severity == "Critical"),
                maintenance_status="Pending",
                latitude=report.latitude,
                longitude=report.longitude,
            )
            db.session.add(new_road)
            db.session.flush()
            db.session.add(
                Traffic(
                    road_id=new_road.road_id,
                    traffic_level=new_road.traffic_level,
                    estimated_disruption=82.0 if new_road.traffic_level == "High" else 55.0,
                    time_period="Peak Morning (08:00-12:00)",
                    alternative_route=f"Alternate detour near {new_road.area}",
                    data_source="Promoted from Citizen Report",
                )
            )
            report.road_id = new_road.road_id
            report.status = "Scheduled"
            created_road = new_road.to_dict()

    db.session.add(
        ReportUpdate(
            report_id=report.report_id,
            status=report.status,
            remarks=report.admin_notes or f"Updated by admin to {report.status}.",
            updated_by=session.get("username", "syam"),
        )
    )
    db.session.commit()
    log_admin_audit(
        session.get("admin_id"),
        "UPDATE_CITIZEN_REPORT",
        "citizen_reports",
        report.report_id,
        f"Updated complaint {report.complaint_id} status={report.status}.",
    )
    return jsonify(
        {
            "message": "Citizen report updated.",
            "report": report.to_dict(include_details=True),
            "created_road": created_road,
        }
    ), 200
