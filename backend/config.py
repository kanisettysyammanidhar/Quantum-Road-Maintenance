import os
from datetime import timedelta
from dotenv import load_dotenv

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BACKEND_DIR = os.path.abspath(os.path.dirname(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))


class Config:
    """Application configuration loaded from environment variables with safe defaults."""

    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-quantum-road-maintenance-secret-key-2026")
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL",
        f"sqlite:///{os.path.join(BACKEND_DIR, 'quantum_road_maintenance.db')}",
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "False").lower() == "true"
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)

    DEFAULT_ADMIN_USERNAME = os.environ.get("DEFAULT_ADMIN_USERNAME", "syam")
    DEFAULT_ADMIN_PASSWORD = os.environ.get("DEFAULT_ADMIN_PASSWORD", "Syam@2006")
    DEFAULT_TEAM_PASSWORD = os.environ.get("DEFAULT_TEAM_PASSWORD", "TeamPass@2026")
    ADMIN_2FA_PIN = os.environ.get("ADMIN_2FA_PIN", "").strip()

    # Optional SMTP settings for real Email OTP delivery during Citizen Registration
    SMTP_HOST = os.environ.get("SMTP_HOST", "").strip()
    SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
    SMTP_USER = os.environ.get("SMTP_USER", "").strip()
    SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "").strip()
    SMTP_FROM_EMAIL = os.environ.get("SMTP_FROM_EMAIL", "").strip() or os.environ.get("SMTP_USER", "noreply@quantumroad.local")
    SMTP_USE_TLS = os.environ.get("SMTP_USE_TLS", "True").lower() == "true"
    OTP_EXPIRE_MINUTES = int(os.environ.get("OTP_EXPIRE_MINUTES", "10"))

    DEFAULT_MAX_QAOA_ROADS = int(os.environ.get("DEFAULT_MAX_QAOA_ROADS", "4"))
    DEFAULT_QAOA_REPS = int(os.environ.get("DEFAULT_QAOA_REPS", "1"))
    DEFAULT_BUDGET = float(os.environ.get("DEFAULT_BUDGET", "500000"))

    MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "5"))
    MAX_CONTENT_LENGTH = 20 * 1024 * 1024  # 20MB max multi-photo request
    LIVE_LOCATION_TIMEOUT_MINUTES = int(os.environ.get("LIVE_LOCATION_TIMEOUT_MINUTES", "30"))
    LOGIN_MAX_ATTEMPTS = int(os.environ.get("LOGIN_MAX_ATTEMPTS", "5"))
    LOGIN_LOCKOUT_MINUTES = int(os.environ.get("LOGIN_LOCKOUT_MINUTES", "10"))

    MAP_PROVIDER = os.environ.get("MAP_PROVIDER", "leaflet-osm")
    NOMINATIM_USER_AGENT = os.environ.get(
        "NOMINATIM_USER_AGENT", "QuantumRoadMaintenanceAcademic/1.0"
    )

    DATASET_DIR = os.path.join(BASE_DIR, "dataset")
    REPORTS_DIR = os.path.join(BASE_DIR, "reports")
    FRONTEND_DIR = os.path.join(BASE_DIR, "frontend")
    UPLOAD_ROOT = os.path.join(BASE_DIR, "uploads")
    COMPLAINT_UPLOAD_DIR = os.path.join(UPLOAD_ROOT, "complaints")
    PROOF_UPLOAD_DIR = os.path.join(UPLOAD_ROOT, "proofs")
    BACKUP_DIR = os.path.join(BASE_DIR, "backups")
