"""
Security utilities: Argon2id password hashing, CSRF token validation, rate limiting,
image file validation, and audit/security logging.
"""

import io
import os
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from flask import request, session
from PIL import Image
from werkzeug.security import check_password_hash

from config import Config
from database.db import db

_argon2_hasher = PasswordHasher()

ALLOWED_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
ALLOWED_PIL_FORMATS = {"JPEG", "PNG", "WEBP"}

# In-memory failed-attempt tracker keyed by (role, identifier, ip)
_FAILED_LOGIN_TRACKER = {}


def utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def hash_password(password: str) -> str:
    """Hash password with Argon2id."""
    return _argon2_hasher.hash(password)


def verify_password(stored_hash: str, plain_password: str) -> bool:
    """
    Verify Argon2id password hashes, with seamless fallback for legacy
    Werkzeug pbkdf2/scrypt hashes already stored in SQLite.
    """
    if not stored_hash or not plain_password:
        return False
    if stored_hash.startswith("$argon2"):
        try:
            return _argon2_hasher.verify(stored_hash, plain_password)
        except (VerifyMismatchError, InvalidHashError):
            return False
    return check_password_hash(stored_hash, plain_password)


def validate_password_strength(password: str, require_strong: bool = False) -> Optional[str]:
    if not password or len(password) < 6:
        return "Password must be at least 6 characters long."
    if require_strong:
        if len(password) < 8:
            return "Password must be at least 8 characters long."
        if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
            return "Password must contain both letters and numbers."
    return None


def validate_mobile_number(phone: str) -> bool:
    digits = re.sub(r"\D", "", phone or "")
    return 10 <= len(digits) <= 15


def sanitize_text(value: str, max_len: int = 1000) -> str:
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(value or "")).strip()
    return cleaned[:max_len]


def get_client_ip() -> str:
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:45]
    return (request.remote_addr or "127.0.0.1")[:45]


def ensure_csrf_token() -> str:
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def validate_csrf_if_browser() -> bool:
    """
    Validate CSRF token when X-CSRF-Token header is provided or when session has
    a CSRF token and request originates from browser outside pytest unit tests.
    """
    from flask import current_app

    if current_app.config.get("TESTING"):
        return True
    expected = session.get("csrf_token")
    if not expected:
        return True
    provided = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token")
    if not provided:
        return False
    return secrets.compare_digest(str(expected), str(provided))


def check_login_lockout(role: str, identifier: str) -> Tuple[bool, int]:
    """Return (is_locked, remaining_seconds)."""
    key = (role.upper(), identifier.lower(), get_client_ip())
    entry = _FAILED_LOGIN_TRACKER.get(key)
    if not entry:
        return False, 0
    locked_until = entry.get("locked_until")
    now = utc_now_naive()
    if locked_until and locked_until > now:
        return True, int((locked_until - now).total_seconds())
    if locked_until and locked_until <= now:
        _FAILED_LOGIN_TRACKER.pop(key, None)
    return False, 0


def record_login_attempt(role: str, identifier: str, success: bool) -> Optional[datetime]:
    key = (role.upper(), identifier.lower(), get_client_ip())
    if success:
        _FAILED_LOGIN_TRACKER.pop(key, None)
        return None

    entry = _FAILED_LOGIN_TRACKER.setdefault(key, {"count": 0, "locked_until": None})
    entry["count"] += 1
    if entry["count"] >= Config.LOGIN_MAX_ATTEMPTS:
        entry["locked_until"] = utc_now_naive() + timedelta(minutes=Config.LOGIN_LOCKOUT_MINUTES)
        return entry["locked_until"]
    return None


def clear_login_lockouts() -> None:
    """Used in test suites to reset in-memory rate limits cleanly."""
    _FAILED_LOGIN_TRACKER.clear()


def validate_and_save_image(file_storage, target_dir: str, prefix: str = "img") -> Tuple[Optional[str], Optional[str]]:
    """
    Validate extension, file size, and actual image header/signature via Pillow,
    then save using a server-generated UUID filename outside executable/static dirs.
    Returns (saved_filename, error_message).
    """
    if not file_storage or not file_storage.filename:
        return None, "Empty file uploaded."

    orig_name = file_storage.filename.strip()
    if "." not in orig_name:
        return None, f"File '{orig_name}' must have a valid image extension (.jpg, .jpeg, .png, .webp)."

    ext = orig_name.rsplit(".", 1)[1].lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        return None, f"Unsupported image format '.{ext}'. Allowed: JPG, JPEG, PNG, WebP."

    raw_bytes = file_storage.read()
    max_bytes = Config.MAX_UPLOAD_MB * 1024 * 1024
    if not raw_bytes:
        return None, f"Uploaded file '{orig_name}' is empty."
    if len(raw_bytes) > max_bytes:
        return None, f"Image '{orig_name}' exceeds the {Config.MAX_UPLOAD_MB}MB size limit."

    # Verify real image signature using Pillow
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            fmt = (img.format or "").upper()
            img.verify()
        if fmt not in ALLOWED_PIL_FORMATS:
            return None, f"Invalid image signature for '{orig_name}'."
    except Exception:
        return None, f"File '{orig_name}' is not a valid image."

    os.makedirs(target_dir, exist_ok=True)
    safe_ext = "jpg" if ext == "jpeg" else ext
    safe_filename = f"{prefix}_{uuid.uuid4().hex}.{safe_ext}"
    dest_path = os.path.join(target_dir, safe_filename)
    with open(dest_path, "wb") as fp:
        fp.write(raw_bytes)

    return safe_filename, None


def log_security_event(
    event_type: str,
    result: str,
    actor_role: str = "SYSTEM",
    actor_identifier: str = "",
    user_id: Optional[int] = None,
) -> None:
    from database.models import SecurityLog

    try:
        entry = SecurityLog(
            user_id=user_id,
            actor_role=actor_role,
            actor_identifier=(actor_identifier or "")[:120],
            event_type=event_type[:80],
            ip_address=get_client_ip(),
            result=result[:150],
        )
        db.session.add(entry)
        db.session.commit()
    except Exception:
        db.session.rollback()


def log_admin_audit(
    admin_id: Optional[int],
    action: str,
    affected_table: str,
    affected_record_id: str,
    description: str,
) -> None:
    from database.models import AdminAuditLog

    try:
        entry = AdminAuditLog(
            admin_id=admin_id,
            action=action[:80],
            affected_table=affected_table[:80],
            affected_record_id=str(affected_record_id)[:60],
            description=description[:500],
        )
        db.session.add(entry)
        db.session.commit()
    except Exception:
        db.session.rollback()
