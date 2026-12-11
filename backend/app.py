import os
import sys

# Ensure backend directory is on Python path regardless of launch directory
BACKEND_DIR = os.path.abspath(os.path.dirname(__file__))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS

from config import Config
from database.db import db
from database.seed import seed_database
from routes.admin_ops import admin_ops_bp
from routes.auth import auth_bp
from routes.dashboard import dashboard_bp
from routes.maintenance import maintenance_bp
from routes.maps_location import maps_bp
from routes.optimization import optimization_bp
from routes.reports import reports_bp
from routes.roads import roads_bp
from routes.schedules import schedules_bp
from routes.team_portal import team_portal_bp
from routes.teams import teams_bp
from routes.traffic import traffic_bp
from routes.user_portal import user_portal_bp
from services.security import validate_csrf_if_browser

CSRF_EXEMPT_PATHS = {
    "/api/login",
    "/api/admin/login",
    "/api/logout",
    "/api/user/login",
    "/api/user/register",
    "/api/user/register/send-otp",
    "/api/user/logout",
    "/api/citizen/login",
    "/api/citizen/register",
    "/api/citizen/register/send-otp",
    "/api/citizen/logout",
    "/api/citizen/password-reset/request",
    "/api/citizen/password-reset/confirm",
    "/api/team/login",
    "/api/team/logout",
}


def create_app(test_config: dict = None, auto_seed: bool = True) -> Flask:
    """Application factory for the Quantum Road Maintenance Scheduling System."""
    app = Flask(
        __name__,
        static_folder=Config.FRONTEND_DIR,
        static_url_path="",
    )
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    CORS(app, supports_credentials=True)
    db.init_app(app)

    # Register API blueprints
    app.register_blueprint(auth_bp)
    app.register_blueprint(roads_bp)
    app.register_blueprint(traffic_bp)
    app.register_blueprint(maintenance_bp)
    app.register_blueprint(teams_bp)
    app.register_blueprint(optimization_bp)
    app.register_blueprint(schedules_bp)
    app.register_blueprint(reports_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(user_portal_bp)
    app.register_blueprint(maps_bp)
    app.register_blueprint(team_portal_bp)
    app.register_blueprint(admin_ops_bp)

    @app.before_request
    def check_csrf():
        if request.method in ("POST", "PUT", "PATCH", "DELETE") and request.path.startswith("/api/"):
            if request.path not in CSRF_EXEMPT_PATHS and not validate_csrf_if_browser():
                return jsonify({"error": "Invalid or missing CSRF security token. Please refresh the page."}), 403

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "geolocation=(self)")
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(413)
    def handle_file_too_large(_err):
        return jsonify({"error": f"Uploaded file exceeds maximum allowed size ({Config.MAX_UPLOAD_MB}MB per image)."}), 413

    @app.errorhandler(500)
    def handle_internal_error(_err):
        return jsonify({"error": "An internal server error occurred. Please try again."}), 500

    @app.route("/api/health", methods=["GET"])
    def health():
        return jsonify({"status": "ok", "service": "Quantum Road Maintenance API"}), 200

    @app.route("/", defaults={"path": "index.html"})
    @app.route("/<path:path>")
    def serve_frontend(path):
        if path.startswith("api/"):
            return jsonify({"error": "API endpoint not found."}), 404
        target = os.path.join(Config.FRONTEND_DIR, path)
        if os.path.isfile(target):
            return send_from_directory(Config.FRONTEND_DIR, path)
        return send_from_directory(Config.FRONTEND_DIR, "index.html")

    if auto_seed:
        with app.app_context():
            seed_database(force=False)

    return app


if __name__ == "__main__":
    application = create_app(auto_seed=True)
    port = int(os.environ.get("PORT", 5000))
    host = os.environ.get("HOST", "0.0.0.0")
    application.run(host=host, port=port, debug=os.environ.get("FLASK_DEBUG", "True").lower() == "true")
