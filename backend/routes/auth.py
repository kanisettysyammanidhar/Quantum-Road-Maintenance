from functools import wraps
from flask import Blueprint, jsonify, request, session
from config import Config
from database.db import db
from database.models import Admin
from services.security import (
    check_login_lockout,
    ensure_csrf_token,
    log_admin_audit,
    log_security_event,
    record_login_attempt,
    validate_password_strength,
)

auth_bp = Blueprint("auth", __name__)


def login_required(f):
    """Decorator protecting API routes behind strict ADMIN role session authentication."""
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("admin_id") or session.get("auth_role") != "ADMIN":
            return jsonify({"error": "Admin authentication required. Please log in."}), 401
        return f(*args, **kwargs)

    return decorated


def _perform_admin_login():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    two_fa_code = str(data.get("two_factor_code") or "").strip()

    if not username or not password:
        return jsonify({"error": "Username and password are required."}), 400

    locked, rem = check_login_lockout("ADMIN", username)
    if locked:
        log_security_event("ADMIN_LOGIN", "Blocked (Rate Limit)", "ADMIN", username)
        return jsonify(
            {"error": f"Too many failed login attempts. Try again in {max(1, rem // 60 + 1)} minute(s)."}
        ), 429

    admin = Admin.query.filter_by(username=username).first()
    if not admin or not admin.check_password(password):
        record_login_attempt("ADMIN", username, success=False)
        log_security_event("ADMIN_LOGIN", "Failed (Invalid Credentials)", "ADMIN", username)
        return jsonify({"error": "Invalid username or password."}), 401

    if admin.two_factor_enabled:
        expected_pin = Config.ADMIN_2FA_PIN or "482910"
        if not two_fa_code:
            return jsonify(
                {
                    "requires_2fa": True,
                    "error": "Two-factor authentication code is required for this admin account.",
                }
            ), 401
        if two_fa_code != expected_pin:
            record_login_attempt("ADMIN", username, success=False)
            log_security_event("ADMIN_2FA", "Failed (Invalid 2FA Code)", "ADMIN", username)
            return jsonify({"error": "Invalid two-factor authentication code."}), 401

    record_login_attempt("ADMIN", username, success=True)
    session.permanent = True
    session["admin_id"] = admin.admin_id
    session["username"] = admin.username
    session["auth_role"] = "ADMIN"
    csrf_token = ensure_csrf_token()
    log_security_event("ADMIN_LOGIN", "Success", "ADMIN", username)

    return jsonify(
        {
            "message": "Login successful.",
            "authenticated": True,
            "role": "ADMIN",
            "csrf_token": csrf_token,
            "user": admin.to_dict(),
        }
    ), 200


@auth_bp.route("/api/login", methods=["POST"])
def login():
    return _perform_admin_login()


@auth_bp.route("/api/admin/login", methods=["POST"])
def admin_login_alias():
    return _perform_admin_login()


@auth_bp.route("/api/logout", methods=["POST"])
def logout():
    uname = session.get("username")
    if uname:
        log_security_event("ADMIN_LOGOUT", "Success", "ADMIN", uname)
    session.pop("admin_id", None)
    session.pop("username", None)
    if session.get("auth_role") == "ADMIN":
        session.pop("auth_role", None)
    return jsonify({"message": "Logged out successfully.", "authenticated": False}), 200


@auth_bp.route("/api/session", methods=["GET"])
def get_session():
    admin_id = session.get("admin_id")
    if not admin_id or session.get("auth_role") != "ADMIN":
        return jsonify({"authenticated": False, "user": None}), 200

    admin = db.session.get(Admin, admin_id)
    if not admin:
        session.pop("admin_id", None)
        session.pop("auth_role", None)
        return jsonify({"authenticated": False, "user": None}), 200

    return jsonify(
        {
            "authenticated": True,
            "role": "ADMIN",
            "csrf_token": ensure_csrf_token(),
            "user": admin.to_dict(),
        }
    ), 200


@auth_bp.route("/api/csrf-token", methods=["GET"])
def get_csrf_token():
    return jsonify({"csrf_token": ensure_csrf_token()}), 200


@auth_bp.route("/api/profile", methods=["GET"])
@login_required
def get_profile():
    admin = db.session.get(Admin, session["admin_id"])
    if not admin:
        return jsonify({"error": "User profile not found."}), 404
    return jsonify({"profile": admin.to_dict()}), 200


@auth_bp.route("/api/profile", methods=["PUT"])
@login_required
def update_profile():
    admin = db.session.get(Admin, session["admin_id"])
    if not admin:
        return jsonify({"error": "User profile not found."}), 404

    data = request.get_json(silent=True) or {}

    if "username" in data:
        new_username = (data.get("username") or "").strip()
        if len(new_username) < 3:
            return jsonify({"error": "Username must be at least 3 characters long."}), 400
        if new_username != admin.username:
            if Admin.query.filter_by(username=new_username).first():
                return jsonify({"error": f"Username '{new_username}' is already taken."}), 400
            admin.username = new_username
            session["username"] = new_username

    if "full_name" in data:
        full_name = (data.get("full_name") or "").strip()
        if not full_name:
            return jsonify({"error": "Full name is required."}), 400
        admin.full_name = full_name

    if "email" in data:
        email = (data.get("email") or "").strip()
        if not email or "@" not in email or "." not in email.split("@")[-1]:
            return jsonify({"error": "Please enter a valid email address."}), 400
        admin.email = email

    if "phone" in data:
        admin.phone = (data.get("phone") or "").strip()
    if "role" in data:
        admin.role = (data.get("role") or "").strip() or admin.role
    if "department" in data:
        admin.department = (data.get("department") or "").strip() or admin.department
    if "bio" in data:
        admin.bio = (data.get("bio") or "").strip()

    db.session.commit()
    log_admin_audit(admin.admin_id, "UPDATE_PROFILE", "admin", admin.admin_id, f"Admin {admin.username} updated profile.")
    return jsonify({"message": "User profile updated successfully.", "profile": admin.to_dict()}), 200


@auth_bp.route("/api/auth/change-password", methods=["POST"])
@login_required
def change_password():
    data = request.get_json(silent=True) or {}
    current_password = data.get("current_password") or ""
    new_password = data.get("new_password") or ""

    pwd_err = validate_password_strength(new_password, require_strong=True)
    if pwd_err:
        return jsonify({"error": pwd_err}), 400

    admin = db.session.get(Admin, session["admin_id"])
    if not admin or not admin.check_password(current_password):
        log_security_event("ADMIN_PASSWORD_CHANGE", "Failed (Wrong Current Password)", "ADMIN", session.get("username", ""))
        return jsonify({"error": "Current password is incorrect."}), 400

    admin.set_password(new_password)
    db.session.commit()
    log_security_event("ADMIN_PASSWORD_CHANGE", "Success", "ADMIN", admin.username)
    log_admin_audit(admin.admin_id, "CHANGE_PASSWORD", "admin", admin.admin_id, "Admin password changed.")
    return jsonify({"message": "Password updated successfully."}), 200


@auth_bp.route("/api/auth/toggle-2fa", methods=["POST"])
@login_required
def toggle_admin_2fa():
    admin = db.session.get(Admin, session["admin_id"])
    data = request.get_json(silent=True) or {}
    enabled = bool(data.get("enabled", False))
    admin.two_factor_enabled = enabled
    db.session.commit()
    log_admin_audit(admin.admin_id, "TOGGLE_2FA", "admin", admin.admin_id, f"Admin 2FA set to {enabled}.")
    return jsonify(
        {
            "message": f"Two-factor authentication {'enabled' if enabled else 'disabled'}.",
            "two_factor_enabled": admin.two_factor_enabled,
        }
    ), 200
