import io
import os
import sys

import pytest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from PIL import Image

from app import create_app
from config import Config
from database.db import db
from database.models import CitizenReport, Constraint, Road, Traffic, User
from database.seed import seed_database
from quantum.classical_solver import solve_classical
from quantum.constraints import generate_time_slots, validate_schedule
from quantum.qaoa_solver import solve_qaoa
from services.security import clear_login_lockouts


@pytest.fixture
def client(tmp_path):
    clear_login_lockouts()
    db_file = tmp_path / "test_road_maintenance.db"
    upload_dir = tmp_path / "uploads"
    backup_dir = tmp_path / "backups"
    app = create_app(
        test_config={
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
            "SECRET_KEY": "test-secret-key",
            "UPLOAD_ROOT": str(upload_dir),
            "COMPLAINT_UPLOAD_DIR": str(upload_dir / "complaints"),
            "PROOF_UPLOAD_DIR": str(upload_dir / "proofs"),
            "BACKUP_DIR": str(backup_dir),
        },
        auto_seed=False,
    )
    with app.app_context():
        seed_database(force=True)
    with app.test_client() as test_client:
        yield test_client
    clear_login_lockouts()


def login_admin(client):
    return client.post(
        "/api/login",
        json={
            "username": Config.DEFAULT_ADMIN_USERNAME,
            "password": Config.DEFAULT_ADMIN_PASSWORD,
        },
    )


def test_auth_login_logout_and_protection(client):
    # Unauthenticated request must return 401
    res = client.get("/api/roads")
    assert res.status_code == 401

    # Invalid credentials
    bad = client.post("/api/login", json={"username": "syam", "password": "wrong"})
    assert bad.status_code == 401

    # Valid login as syam with configured password Syam@2006
    assert Config.DEFAULT_ADMIN_PASSWORD == "Syam@2006"
    ok = login_admin(client)
    assert ok.status_code == 200
    assert ok.get_json()["authenticated"] is True
    assert ok.get_json()["user"]["username"] == "syam"

    sess = client.get("/api/session")
    assert sess.status_code == 200
    assert sess.get_json()["authenticated"] is True

    # Profile fetch & update
    prof = client.get("/api/profile")
    assert prof.status_code == 200
    assert prof.get_json()["profile"]["username"] == "syam"

    bad_email = client.put("/api/profile", json={"email": "not-an-email"})
    assert bad_email.status_code == 400

    upd_prof = client.put(
        "/api/profile",
        json={
            "full_name": "Syam Kumar",
            "email": "syam.kumar@roadauthority.gov.in",
            "phone": "+91 99887 76655",
            "role": "Lead Highway Planner",
            "department": "Smart Mobility Cell",
            "bio": "Coordinating quantum-assisted roadworks.",
        },
    )
    assert upd_prof.status_code == 200
    assert upd_prof.get_json()["profile"]["full_name"] == "Syam Kumar"

    # Logout
    out = client.post("/api/logout")
    assert out.status_code == 200
    assert client.get("/api/roads").status_code == 401
    assert client.get("/api/profile").status_code == 401


def test_road_crud_validation_and_relationships(client):
    login_admin(client)

    # Validation error for negative cost
    bad_road = client.post(
        "/api/roads",
        json={
            "road_name": "Invalid Road",
            "location": "Sector 1",
            "area": "Zone Z",
            "road_condition": "Poor",
            "traffic_level": "High",
            "priority": "High",
            "repair_cost": -100,
            "repair_duration": 4,
        },
    )
    assert bad_road.status_code == 400

    # Create valid road
    create_res = client.post(
        "/api/roads",
        json={
            "road_name": "Test Metro Link",
            "location": "Metro Gate 1",
            "area": "Zone B",
            "road_condition": "Critical",
            "traffic_level": "High",
            "priority": "Emergency",
            "repair_cost": 75000,
            "repair_duration": 4,
            "emergency_route": True,
        },
    )
    assert create_res.status_code == 201
    road_id = create_res.get_json()["road"]["road_id"]

    # Filter & search
    filtered = client.get("/api/roads?search=Metro&priority=Emergency")
    assert filtered.status_code == 200
    assert any(r["road_id"] == road_id for r in filtered.get_json()["roads"])

    # Update road
    upd = client.put(f"/api/roads/{road_id}", json={"road_condition": "Poor", "repair_cost": 80000})
    assert upd.status_code == 200
    assert upd.get_json()["road"]["repair_cost"] == 80000.0

    # Delete road and verify cascading cleanup of auto-created Traffic record
    del_res = client.delete(f"/api/roads/{road_id}")
    assert del_res.status_code == 200
    with client.application.app_context():
        assert Road.query.get(road_id) is None
        assert Traffic.query.filter_by(road_id=road_id).count() == 0


def test_dashboard_traffic_teams_maintenance_and_settings(client):
    login_admin(client)

    assert client.get("/api/dashboard/stats").status_code == 200
    assert client.get("/api/dashboard/charts").status_code == 200
    assert client.get("/api/dashboard/overview").status_code == 200

    # Traffic update
    t_res = client.post(
        "/api/traffic",
        json={"road_id": 1, "traffic_level": "High", "estimated_disruption": 91.5},
    )
    assert t_res.status_code == 201
    assert client.get("/api/traffic").status_code == 200

    # Teams CRUD + Admin-only team login & password management
    client.post("/api/logout")
    assert (
        client.post(
            "/api/teams",
            json={"team_name": "Unauthorized Team", "username": "unauth_team", "password": "CrewPass@123"},
        ).status_code
        == 401
    )
    assert login_admin(client).status_code == 200

    team_res = client.post(
        "/api/teams",
        json={
            "team_name": "Team Test",
            "username": "team_test_crew",
            "password": "CrewInit@2026",
            "specialization": "Bridges",
            "availability_status": "Available",
        },
    )
    assert team_res.status_code == 201
    team_json = team_res.get_json()["team"]
    assert "password_hash" not in team_json
    tid = team_json["team_id"]
    assert client.put(f"/api/teams/{tid}", json={"availability_status": "Busy"}).status_code == 200

    # Admin sets a new password for the team; old fails and new succeeds on team login
    assert client.put(f"/api/teams/{tid}/password", json={"new_password": "CrewUpdated@2026"}).status_code == 200
    assert client.post("/api/team/login", json={"username": "team_test_crew", "password": "CrewInit@2026"}).status_code == 401
    assert client.post("/api/team/login", json={"username": "team_test_crew", "password": "CrewUpdated@2026"}).status_code == 200
    client.post("/api/team/logout")

    # Re-authenticate as admin to delete team and continue admin checks
    assert login_admin(client).status_code == 200
    assert client.delete(f"/api/teams/{tid}").status_code == 200

    # Maintenance log
    m_res = client.post(
        "/api/maintenance",
        json={"road_id": 3, "assigned_team": "Team Alpha", "maintenance_status": "In Progress"},
    )
    assert m_res.status_code == 201
    mid = m_res.get_json()["maintenance"]["maintenance_id"]
    assert client.put(f"/api/maintenance/{mid}", json={"maintenance_status": "Completed"}).status_code == 200

    # Settings
    assert client.get("/api/settings").status_code == 200
    assert client.put("/api/settings", json={"w1_traffic": 1.2, "default_budget": 450000}).status_code == 200


def test_constraints_budget_team_and_emergency_protection():
    roads = [
        {
            "road_id": 1, "road_name": "Emerg A", "road_condition": "Critical",
            "traffic_level": "High", "priority": "Emergency", "repair_cost": 100000,
            "repair_duration": 4, "emergency_route": True, "preferred_team": "Team Alpha",
        },
        {
            "road_id": 2, "road_name": "Emerg B", "road_condition": "Poor",
            "traffic_level": "High", "priority": "Emergency", "repair_cost": 100000,
            "repair_duration": 4, "emergency_route": True, "preferred_team": "Team Alpha",
        },
    ]
    slots = generate_time_slots("2026-12-07", "2026-12-09", num_slots=2)
    teams = [{"team_id": 1, "team_name": "Team Alpha", "availability_status": "Available"}]

    # Both emergency routes in same slot with only 1 team -> must fail validation
    bad_val = validate_schedule(
        assignments={1: 0, 2: 0},
        roads=roads,
        slots=slots,
        available_teams=teams,
        conflict_pairs=set(),
        budget=300000,
    )
    assert bad_val["is_feasible"] is False
    assert bad_val["conflict_count"] >= 2

    # Budget exceeded -> must fail validation
    over_budget = validate_schedule(
        assignments={1: 0, 2: 1},
        roads=roads,
        slots=slots,
        available_teams=teams,
        conflict_pairs=set(),
        budget=150000,
    )
    assert over_budget["is_feasible"] is False

    # Separate slots & sufficient budget -> feasible
    good_val = validate_schedule(
        assignments={1: 0, 2: 1},
        roads=roads,
        slots=slots,
        available_teams=teams,
        conflict_pairs=set(),
        budget=250000,
    )
    assert good_val["is_feasible"] is True


def test_classical_and_qaoa_solvers_directly():
    roads = [
        {
            "road_id": 1, "road_name": "MG Road", "location": "CBD", "area": "Zone A",
            "road_condition": "Critical", "traffic_level": "High", "priority": "Emergency",
            "repair_cost": 85000, "repair_duration": 4, "emergency_route": True,
            "preferred_team": "Team Alpha", "estimated_disruption": 88.5,
        },
        {
            "road_id": 2, "road_name": "Hospital Rd", "location": "Med Jct", "area": "Zone A",
            "road_condition": "Poor", "traffic_level": "High", "priority": "Emergency",
            "repair_cost": 95000, "repair_duration": 4, "emergency_route": True,
            "preferred_team": "Team Beta", "estimated_disruption": 92.0,
        },
        {
            "road_id": 3, "road_name": "Lake Blvd", "location": "West", "area": "Zone C",
            "road_condition": "Moderate", "traffic_level": "Low", "priority": "Medium",
            "repair_cost": 42000, "repair_duration": 3, "emergency_route": False,
            "preferred_team": "Team Gamma", "estimated_disruption": 24.5,
        },
    ]
    slots = generate_time_slots("2026-12-07", "2026-12-09", num_slots=3)
    teams = [
        {"team_id": 1, "team_name": "Team Alpha", "specialization": "Asphalt"},
        {"team_id": 2, "team_name": "Team Beta", "specialization": "Emergency"},
    ]
    constraints = [{"road_id": 1, "constraint_type": "conflict_road", "constraint_value": "2"}]
    weights = {"w1_traffic": 1.0, "w2_cost": 0.5, "w3_priority": 1.5, "w4_conflict": 2.5}

    c_res = solve_classical(roads, slots, teams, constraints, budget=300000, weights=weights)
    q_res = solve_qaoa(roads, slots, teams, constraints, budget=300000, weights=weights, reps=1, max_iter=25)

    assert c_res["is_feasible"] is True
    assert q_res["is_feasible"] is True
    assert c_res["conflict_count"] == 0
    assert q_res["conflict_count"] == 0


def test_optimization_apis_comparison_what_if_schedules_and_exports(client):
    login_admin(client)

    # Compare endpoint
    cmp_res = client.post("/api/optimize/compare", json={"max_qaoa_roads": 3, "num_slots": 3, "budget": 500000})
    assert cmp_res.status_code == 200
    cmp_data = cmp_res.get_json()
    assert "classical" in cmp_data and "quantum" in cmp_data

    # What-If simulation endpoint
    sim_res = client.post(
        "/api/optimize/what-if",
        json={"base_budget": 500000, "new_budget": 180000, "new_team_count": 2, "new_num_slots": 3},
    )
    assert sim_res.status_code == 200
    assert "deltas" in sim_res.get_json()

    # Approved schedule overwrite protection
    sched_payload = {
        "road_id": 4,
        "team_id": 1,
        "maintenance_date": "2026-12-09",
        "start_time": "22:00",
        "end_time": "02:00",
        "estimated_cost": 62000,
        "expected_disruption": 20.5,
        "schedule_status": "Recommended",
    }
    # Road 4 is seeded as Approved -> without force_overwrite must return 409
    conflict_save = client.post("/api/schedules", json={"schedules": [sched_payload], "force_overwrite": False})
    assert conflict_save.status_code == 409

    # With force_overwrite=True succeeds
    forced_save = client.post("/api/schedules", json={"schedules": [sched_payload], "force_overwrite": True})
    assert forced_save.status_code == 201
    sid = forced_save.get_json()["schedules"][0]["schedule_id"]
    assert client.put(f"/api/schedules/{sid}", json={"schedule_status": "Approved"}).status_code == 200

    # Reports preview + CSV + PDF exports
    assert client.get("/api/reports?type=comparison").status_code == 200
    csv_res = client.get("/api/reports/export/csv?type=schedule")
    assert csv_res.status_code == 200
    assert b"Road Name" in csv_res.data

    pdf_res = client.get("/api/reports/export/pdf?type=schedule")
    assert pdf_res.status_code == 200
    assert pdf_res.data.startswith(b"%PDF")


def test_user_registration_login_reporting_live_map_and_admin_visibility(client):
    # Public live map overview works without login and exposes no user PII
    pub = client.get("/api/public/map-overview")
    assert pub.status_code == 200
    pub_data = pub.get_json()
    assert len(pub_data["roads"]) >= 12
    assert len(pub_data["reports"]) >= 3

    # User portal endpoints require user login
    assert client.get("/api/user/map-data").status_code == 401

    # Registration without Email OTP or with invalid OTP must be rejected
    no_otp = client.post(
        "/api/user/register",
        json={
            "full_name": "Priya Sharma",
            "username": "priya_citizen",
            "email": "priya@example.com",
            "phone": "+91 98111 22334",
            "password": "UserSecret@123",
        },
    )
    assert no_otp.status_code == 400

    otp_req = client.post(
        "/api/citizen/register/send-otp",
        json={"email": "priya@example.com", "full_name": "Priya Sharma"},
    )
    assert otp_req.status_code == 200
    priya_otp = otp_req.get_json()["preview_otp"]
    assert len(priya_otp) == 6

    bad_otp = client.post(
        "/api/user/register",
        json={
            "full_name": "Priya Sharma",
            "username": "priya_citizen",
            "email": "priya@example.com",
            "phone": "+91 98111 22334",
            "otp": "000000",
            "password": "UserSecret@123",
        },
    )
    assert bad_otp.status_code == 400

    # Register a new citizen user with valid Email OTP
    reg = client.post(
        "/api/user/register",
        json={
            "full_name": "Priya Sharma",
            "username": "priya_citizen",
            "email": "priya@example.com",
            "phone": "+91 98111 22334",
            "otp": priya_otp,
            "password": "UserSecret@123",
        },
    )
    assert reg.status_code == 201
    new_user_id = reg.get_json()["user"]["user_id"]

    # Duplicate email blocked
    dup_otp = client.post(
        "/api/citizen/register/send-otp",
        json={"email": "priya@example.com", "full_name": "Priya Duplicate"},
    )
    assert dup_otp.status_code == 400

    # Duplicate username blocked
    otp_req2 = client.post(
        "/api/citizen/register/send-otp",
        json={"email": "priya2@example.com", "full_name": "Priya Duplicate"},
    )
    assert otp_req2.status_code == 200
    dup = client.post(
        "/api/user/register",
        json={
            "full_name": "Priya Duplicate",
            "username": "priya_citizen",
            "email": "priya2@example.com",
            "otp": otp_req2.get_json()["preview_otp"],
            "password": "UserSecret@123",
        },
    )
    assert dup.status_code == 400

    # User login
    u_login = client.post(
        "/api/user/login",
        json={"username": "priya_citizen", "password": "UserSecret@123"},
    )
    assert u_login.status_code == 200
    assert u_login.get_json()["authenticated"] is True

    # User fetches & updates own profile
    u_prof = client.get("/api/user/profile")
    assert u_prof.status_code == 200
    u_prof_upd = client.put(
        "/api/user/profile",
        json={
            "full_name": "Priya S. Rao",
            "phone": "+91 98111 99999",
            "address": "100 Feet Road, Indiranagar",
            "bio": "Daily commuter on Zone B corridor.",
        },
    )
    assert u_prof_upd.status_code == 200
    assert u_prof_upd.get_json()["profile"]["address"] == "100 Feet Road, Indiranagar"

    # Local geocoding endpoint for address-to-map lookup
    geo1 = client.get("/api/geocode/local?q=MG%20Road")
    assert geo1.status_code == 200
    assert geo1.get_json()["found"] is True
    geo2 = client.get("/api/geocode/local?q=Indiranagar")
    assert geo2.status_code == 200
    assert geo2.get_json()["found"] is True

    # User fetches live map data & submits a road issue report
    u_map = client.get("/api/user/map-data")
    assert u_map.status_code == 200
    rep_res = client.post(
        "/api/user/reports",
        json={
            "title": "Severe waterlogging near Tech Park",
            "location_name": "Outer Ring Service Lane",
            "area": "Zone B",
            "issue_type": "Drainage & Flooding",
            "severity": "Critical",
            "description": "Blocked culvert flooding two lanes.",
            "latitude": 12.9831,
            "longitude": 77.6392,
        },
    )
    assert rep_res.status_code == 201
    report_id = rep_res.get_json()["report"]["report_id"]

    # User logs out
    assert client.post("/api/user/logout").status_code == 200
    assert client.get("/api/user/map-data").status_code == 401

    # Admin logs in and sees the registered user, login timestamp, and submitted report
    assert login_admin(client).status_code == 200
    adm_users = client.get("/api/admin/users")
    assert adm_users.status_code == 200
    users_list = adm_users.get_json()["users"]
    priya = next((u for u in users_list if u["user_id"] == new_user_id), None)
    assert priya is not None
    assert priya["last_login_at"] is not None
    assert priya["report_count"] == 1

    adm_reps = client.get("/api/admin/user-reports")
    assert adm_reps.status_code == 200
    assert any(r["report_id"] == report_id for r in adm_reps.get_json()["reports"])

    # Admin promotes citizen report into a Pending Road
    promo = client.put(
        f"/api/admin/user-reports/{report_id}",
        json={"promote_to_road": True, "admin_notes": "Converted to repair task"},
    )
    assert promo.status_code == 200
    assert promo.get_json()["created_road"] is not None
    assert promo.get_json()["report"]["status"] == "Scheduled"

    # Admin disables user and verifies user cannot log in
    assert client.put(f"/api/admin/users/{new_user_id}", json={"is_active": False}).status_code == 200
    disabled_login = client.post(
        "/api/user/login",
        json={"username": "priya_citizen", "password": "UserSecret@123"},
    )
    assert disabled_login.status_code == 403


def _make_sample_png_bytes():
    buf = io.BytesIO()
    img = Image.new("RGB", (32, 32), color=(37, 99, 235))
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf


def test_citizen_photos_live_location_team_portal_database_backup_and_security(client):
    # 1. Citizen requests Email OTP, registers (Argon2id hash stored, never exposed) & logs in
    arjun_otp_res = client.post(
        "/api/citizen/register/send-otp",
        json={"email": "arjun@example.com", "full_name": "Arjun Nair"},
    )
    assert arjun_otp_res.status_code == 200
    arjun_otp = arjun_otp_res.get_json()["preview_otp"]

    reg = client.post(
        "/api/citizen/register",
        json={
            "full_name": "Arjun Nair",
            "email": "arjun@example.com",
            "phone": "+91 98765 00112",
            "otp": arjun_otp,
            "password": "CitizenPass@99",
            "confirm_password": "CitizenPass@99",
        },
    )
    assert reg.status_code == 201
    arjun_id = reg.get_json()["user"]["user_id"]
    with client.application.app_context():
        u_row = db.session.get(User, arjun_id)
        assert u_row.password_hash.startswith("$argon2id$")

    assert client.post("/api/citizen/login", json={"email": "arjun@example.com", "password": "CitizenPass@99"}).status_code == 200

    # Role escalation attempt ignored & citizen blocked from admin/database/backup endpoints
    prof_upd = client.put("/api/citizen/profile", json={"full_name": "Arjun S. Nair", "role": "ADMIN"})
    assert prof_upd.status_code == 200
    assert prof_upd.get_json()["profile"]["role"] == "CITIZEN"
    assert client.get("/api/admin/database/overview").status_code == 401
    assert client.get("/api/admin/location/active").status_code == 401
    assert client.get("/api/admin/database/backups/1/download").status_code == 401

    # Citizen cannot view another citizen's complaint (#1 belongs to citizen1)
    assert client.get("/api/citizen/reports/1").status_code == 403

    # Reject multipart complaint submission without any road photograph
    missing_photo = client.post(
        "/api/citizen/reports",
        data={
            "road_name": "Test Road No Photo",
            "area": "Zone A",
            "district": "Bengaluru Urban",
            "state": "Karnataka",
            "address": "Test Address",
            "problem_type": "Pothole",
            "severity": "High",
            "latitude": "12.9716",
            "longitude": "77.5946",
            "description": "Missing photo check",
        },
        content_type="multipart/form-data",
    )
    assert missing_photo.status_code == 400
    assert "photograph" in missing_photo.get_json()["error"].lower()

    # Reject invalid image upload
    bad_upload = client.post(
        "/api/citizen/reports",
        data={
            "road_name": "Test Road",
            "area": "Zone A",
            "district": "Bengaluru Urban",
            "state": "Karnataka",
            "address": "Test Address",
            "problem_type": "Pothole",
            "severity": "High",
            "latitude": "12.9716",
            "longitude": "77.5946",
            "description": "Invalid file upload check",
            "photos": (io.BytesIO(b"not-an-image"), "malware.exe"),
        },
        content_type="multipart/form-data",
    )
    assert bad_upload.status_code == 400

    # Valid multi-photo complaint submission
    good_upload = client.post(
        "/api/citizen/reports",
        data={
            "road_name": "Residency Road",
            "area": "Zone A",
            "district": "Bengaluru Urban",
            "state": "Karnataka",
            "address": "Residency Road Cross, Zone A",
            "problem_type": "Broken Road",
            "severity": "Critical",
            "latitude": "12.9722",
            "longitude": "77.6011",
            "description": "Broken pavement causing traffic bottleneck",
            "photos": (_make_sample_png_bytes(), "damage.png"),
        },
        content_type="multipart/form-data",
    )
    assert good_upload.status_code == 201
    rep_data = good_upload.get_json()["report"]
    rep_id = rep_data["report_id"]
    assert rep_data["complaint_id"].startswith("CMP-2026-")
    assert rep_data["status"] == "Pending"
    assert len(rep_data["photo_urls"]) == 1

    # Citizen dashboard & notifications
    dash = client.get("/api/citizen/dashboard")
    assert dash.status_code == 200
    assert dash.get_json()["stats"]["total_reports"] == 1

    # Geocode & reverse geocode endpoints
    assert client.get("/api/maps/geocode?q=Zone%20A").status_code == 200
    assert client.get("/api/maps/reverse-geocode?lat=12.9756&lng=77.6050").status_code == 200

    # Optional Live Location Sharing requires consent; stops cleanly and blocks updates after stop
    assert client.post("/api/location/share/start", json={"consent_status": False, "latitude": 12.97, "longitude": 77.60}).status_code == 400
    start_live = client.post(
        "/api/location/share/start",
        json={"consent_status": True, "latitude": 12.972, "longitude": 77.601, "report_id": rep_id},
    )
    assert start_live.status_code == 201
    sess_id = start_live.get_json()["session"]["session_id"]
    assert client.post("/api/location/share/update", json={"session_id": sess_id, "latitude": 12.973, "longitude": 77.602}).status_code == 200
    assert client.post("/api/location/share/stop", json={"session_id": sess_id}).status_code == 200
    assert client.post("/api/location/share/update", json={"session_id": sess_id, "latitude": 12.974, "longitude": 77.603}).status_code == 400

    # 2. Admin logs in, inspects uploaded complaint photo, views 4-layer map, verifies complaint into optimization queue
    assert login_admin(client).status_code == 200
    adm_reports = client.get("/api/admin/reports")
    assert adm_reports.status_code == 200
    matching_rep = [r for r in adm_reports.get_json()["reports"] if r["report_id"] == rep_id]
    assert len(matching_rep) == 1 and len(matching_rep[0]["photo_urls"]) == 1
    photo_fetch = client.get(matching_rep[0]["photo_urls"][0])
    assert photo_fetch.status_code == 200

    map_layers = client.get("/api/admin/map/complaints")
    assert map_layers.status_code == 200
    assert "damaged_roads" in map_layers.get_json()["layers"]

    verify_res = client.put(
        f"/api/admin/reports/{rep_id}/verify",
        json={"priority": "Emergency", "assigned_team_id": 1, "admin_remarks": "Verified urgent repair", "convert_to_job": True},
    )
    assert verify_res.status_code == 200
    created_road_id = verify_res.get_json()["road"]["road_id"]

    # Re-verifying same complaint must not create a duplicate road job
    verify_again = client.put(f"/api/admin/reports/{rep_id}/verify", json={"convert_to_job": True})
    assert verify_again.status_code == 200
    assert verify_again.get_json()["road"]["road_id"] == created_road_id

    # Admin DB overview, records (no password hashes exposed), backup, download, restore & audit log
    db_ov = client.get("/api/admin/database/overview")
    assert db_ov.status_code == 200
    assert db_ov.get_json()["health"] == "Healthy"

    db_users = client.get("/api/admin/database/records?table=users")
    assert db_users.status_code == 200
    for u in db_users.get_json()["records"]:
        assert "password_hash" not in u

    bkp = client.post("/api/admin/database/backup", json={})
    assert bkp.status_code == 201
    bkp_id = bkp.get_json()["backup"]["backup_id"]
    assert client.get(f"/api/admin/database/backups/{bkp_id}/download").status_code == 200

    restore_res = client.post(
        "/api/admin/database/restore",
        json={"backup_id": bkp_id, "confirmed": True, "admin_password": Config.DEFAULT_ADMIN_PASSWORD},
    )
    assert restore_res.status_code == 200
    assert len(client.get("/api/admin/audit-logs").get_json()["logs"]) >= 2

    # 3. Maintenance Team logs in, views assigned job, updates status, uploads completion proof
    t_login = client.post("/api/team/login", json={"username": "team_alpha", "password": Config.DEFAULT_TEAM_PASSWORD})
    assert t_login.status_code == 200
    assert client.get("/api/admin/database/overview").status_code == 401  # Team cannot access admin DB

    jobs_res = client.get("/api/maintenance/jobs")
    assert jobs_res.status_code == 200
    assert any(j["report_id"] == rep_id for j in jobs_res.get_json()["complaint_jobs"])

    assert client.put(f"/api/maintenance/jobs/{rep_id}/status", json={"status": "In Progress"}).status_code == 200
    proof_res = client.post(
        f"/api/maintenance/jobs/{rep_id}/proof",
        data={
            "completion_remarks": "Resurfaced and cured",
            "mark_completed": "true",
            "photo": (_make_sample_png_bytes(), "completed.png"),
        },
        content_type="multipart/form-data",
    )
    assert proof_res.status_code == 201
    assert proof_res.get_json()["job"]["status"] == "Completed"


def test_login_rate_limiting_lockout(client):
    clear_login_lockouts()
    for _ in range(Config.LOGIN_MAX_ATTEMPTS):
        res = client.post("/api/citizen/login", json={"username": "citizen1", "password": "bad"})
        assert res.status_code == 401
    locked_res = client.post("/api/citizen/login", json={"username": "citizen1", "password": "UserPass@2026"})
    assert locked_res.status_code == 429
    clear_login_lockouts()
