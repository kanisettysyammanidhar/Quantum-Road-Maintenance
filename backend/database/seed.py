import os
import sys

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import pandas as pd
from sqlalchemy import text
from config import Config
from database.db import db
from database.models import (
    Admin,
    AppSetting,
    CitizenReport,
    Constraint,
    EmailOTP,
    Maintenance,
    MaintenanceTeam,
    Notification,
    ReportUpdate,
    Road,
    Schedule,
    Traffic,
    User,
)

# Realistic simulated urban coordinates centered around a metropolitan grid
ROAD_COORDINATES = {
    1: (12.9756, 77.6050),
    2: (12.9690, 77.5990),
    3: (12.9825, 77.6380),
    4: (12.9780, 77.5720),
    5: (12.9585, 77.6190),
    6: (12.9915, 77.5880),
    7: (12.9480, 77.5520),
    8: (12.9630, 77.5790),
    9: (12.9665, 77.5845),
    10: (13.0050, 77.6180),
    11: (12.9510, 77.6040),
    12: (12.9420, 77.6320),
}

DEFAULT_SETTINGS = {
    "w1_traffic": "1.0",
    "w2_cost": "0.5",
    "w3_priority": "1.5",
    "w4_conflict": "2.5",
    "default_budget": str(int(Config.DEFAULT_BUDGET)),
    "max_qaoa_roads": str(Config.DEFAULT_MAX_QAOA_ROADS),
    "qaoa_reps": str(Config.DEFAULT_QAOA_REPS),
}


def _add_column_if_missing(table: str, column: str, alter_sql: str) -> None:
    rows = db.session.execute(text(f"PRAGMA table_info({table})")).fetchall()
    existing_cols = {r[1] for r in rows}
    if existing_cols and column not in existing_cols:
        db.session.execute(text(alter_sql))


def _ensure_schema_migrations() -> None:
    """Safely add new columns to pre-existing SQLite tables without deleting data."""
    admin_cols = {
        "full_name": "ALTER TABLE admin ADD COLUMN full_name VARCHAR(120) NOT NULL DEFAULT 'Syam'",
        "email": "ALTER TABLE admin ADD COLUMN email VARCHAR(150) NOT NULL DEFAULT 'syam@roadauthority.gov.in'",
        "phone": "ALTER TABLE admin ADD COLUMN phone VARCHAR(40) NOT NULL DEFAULT '+91 98765 43210'",
        "role": "ALTER TABLE admin ADD COLUMN role VARCHAR(120) NOT NULL DEFAULT 'Road Maintenance Administrator'",
        "department": "ALTER TABLE admin ADD COLUMN department VARCHAR(150) NOT NULL DEFAULT 'Urban Infrastructure & Traffic Planning Division'",
        "bio": "ALTER TABLE admin ADD COLUMN bio TEXT NOT NULL DEFAULT 'Administrator managing intelligent road maintenance scheduling and traffic disruption minimization.'",
        "two_factor_enabled": "ALTER TABLE admin ADD COLUMN two_factor_enabled BOOLEAN NOT NULL DEFAULT 0",
    }
    for col, sql in admin_cols.items():
        _add_column_if_missing("admin", col, sql)

    road_cols = {
        "latitude": "ALTER TABLE roads ADD COLUMN latitude FLOAT NOT NULL DEFAULT 12.9716",
        "longitude": "ALTER TABLE roads ADD COLUMN longitude FLOAT NOT NULL DEFAULT 77.5946",
        "is_archived": "ALTER TABLE roads ADD COLUMN is_archived BOOLEAN NOT NULL DEFAULT 0",
    }
    for col, sql in road_cols.items():
        _add_column_if_missing("roads", col, sql)

    team_cols = {
        "username": "ALTER TABLE maintenance_teams ADD COLUMN username VARCHAR(80)",
        "email": "ALTER TABLE maintenance_teams ADD COLUMN email VARCHAR(150)",
        "phone": "ALTER TABLE maintenance_teams ADD COLUMN phone VARCHAR(40)",
        "password_hash": "ALTER TABLE maintenance_teams ADD COLUMN password_hash VARCHAR(256)",
        "role": "ALTER TABLE maintenance_teams ADD COLUMN role VARCHAR(30) NOT NULL DEFAULT 'MAINTENANCE_TEAM'",
        "is_active": "ALTER TABLE maintenance_teams ADD COLUMN is_active BOOLEAN NOT NULL DEFAULT 1",
        "last_login_at": "ALTER TABLE maintenance_teams ADD COLUMN last_login_at DATETIME",
    }
    for col, sql in team_cols.items():
        _add_column_if_missing("maintenance_teams", col, sql)

    user_cols = {
        "address": "ALTER TABLE users ADD COLUMN address VARCHAR(250)",
        "bio": "ALTER TABLE users ADD COLUMN bio TEXT",
        "role": "ALTER TABLE users ADD COLUMN role VARCHAR(30) NOT NULL DEFAULT 'CITIZEN'",
        "account_status": "ALTER TABLE users ADD COLUMN account_status VARCHAR(30) NOT NULL DEFAULT 'Active'",
        "reset_token_hash": "ALTER TABLE users ADD COLUMN reset_token_hash VARCHAR(256)",
        "reset_token_expires_at": "ALTER TABLE users ADD COLUMN reset_token_expires_at DATETIME",
        "updated_at": "ALTER TABLE users ADD COLUMN updated_at DATETIME",
    }
    for col, sql in user_cols.items():
        _add_column_if_missing("users", col, sql)

    report_cols = {
        "complaint_id": "ALTER TABLE citizen_reports ADD COLUMN complaint_id VARCHAR(40)",
        "assigned_team_id": "ALTER TABLE citizen_reports ADD COLUMN assigned_team_id INTEGER",
        "road_name": "ALTER TABLE citizen_reports ADD COLUMN road_name VARCHAR(150)",
        "district": "ALTER TABLE citizen_reports ADD COLUMN district VARCHAR(100) NOT NULL DEFAULT 'Bengaluru Urban'",
        "state": "ALTER TABLE citizen_reports ADD COLUMN state VARCHAR(100) NOT NULL DEFAULT 'Karnataka'",
        "address": "ALTER TABLE citizen_reports ADD COLUMN address VARCHAR(255)",
        "remarks": "ALTER TABLE citizen_reports ADD COLUMN remarks TEXT",
        "photo_paths": "ALTER TABLE citizen_reports ADD COLUMN photo_paths TEXT",
        "priority": "ALTER TABLE citizen_reports ADD COLUMN priority VARCHAR(20) NOT NULL DEFAULT 'Medium'",
        "is_duplicate_of": "ALTER TABLE citizen_reports ADD COLUMN is_duplicate_of INTEGER",
        "is_archived": "ALTER TABLE citizen_reports ADD COLUMN is_archived BOOLEAN NOT NULL DEFAULT 0",
        "updated_at": "ALTER TABLE citizen_reports ADD COLUMN updated_at DATETIME",
    }
    for col, sql in report_cols.items():
        _add_column_if_missing("citizen_reports", col, sql)

    _add_column_if_missing("maintenance", "is_archived", "ALTER TABLE maintenance ADD COLUMN is_archived BOOLEAN NOT NULL DEFAULT 0")
    _add_column_if_missing("schedules", "is_archived", "ALTER TABLE schedules ADD COLUMN is_archived BOOLEAN NOT NULL DEFAULT 0")

    db.session.commit()

    # Ensure unique index on complaint_id if not yet created
    db.session.execute(
        text("CREATE UNIQUE INDEX IF NOT EXISTS ix_citizen_reports_complaint_id ON citizen_reports (complaint_id)")
    )
    db.session.execute(
        text("CREATE UNIQUE INDEX IF NOT EXISTS ix_maintenance_teams_username ON maintenance_teams (username)")
    )
    db.session.commit()

    # Backfill distinct coordinates on existing seeded roads if still at default
    for r_id, (lat, lng) in ROAD_COORDINATES.items():
        r = db.session.get(Road, r_id)
        if r and abs(r.latitude - 12.9716) < 1e-6 and abs(r.longitude - 77.5946) < 1e-6:
            r.latitude = lat
            r.longitude = lng
    db.session.commit()


def _backfill_team_accounts_and_complaints() -> None:
    """Ensure every MaintenanceTeam has a separate login username & password, and reports have complaint_id."""
    teams = MaintenanceTeam.query.all()
    for t in teams:
        if not t.username:
            slug = t.team_name.lower().replace(" ", "_")
            t.username = slug
        if not t.email:
            t.email = f"{t.username}@roadauthority.gov.in"
        if not t.phone:
            t.phone = f"+91 90000 000{t.team_id:02d}"
        if not t.password_hash:
            t.set_password(Config.DEFAULT_TEAM_PASSWORD)
        if not t.role:
            t.role = "MAINTENANCE_TEAM"

    reports = CitizenReport.query.all()
    for rep in reports:
        if not rep.complaint_id:
            rep.complaint_id = f"CMP-2026-{rep.report_id:04d}"
        if not rep.road_name:
            rep.road_name = rep.road.road_name if rep.road else rep.location_name
        if not rep.address:
            rep.address = f"{rep.location_name}, {rep.area}, {rep.district}"
        if rep.status == "Submitted":
            rep.status = "Pending"
        if not rep.priority:
            prio_map = {"Critical": "Emergency", "High": "High", "Medium": "Medium", "Low": "Low"}
            rep.priority = prio_map.get(rep.severity, "Medium")
        if not rep.updates:
            db.session.add(
                ReportUpdate(
                    report_id=rep.report_id,
                    status=rep.status,
                    remarks=rep.admin_notes or "Complaint submitted and logged for review.",
                    updated_by="System",
                )
            )
    db.session.commit()


def seed_database(force: bool = False) -> dict:
    """Initialize tables and seed simulated sample data without destroying existing data unless force=True."""
    os.makedirs(Config.COMPLAINT_UPLOAD_DIR, exist_ok=True)
    os.makedirs(Config.PROOF_UPLOAD_DIR, exist_ok=True)
    os.makedirs(Config.BACKUP_DIR, exist_ok=True)

    db.create_all()
    _ensure_schema_migrations()

    summary = {
        "admin_created": False,
        "teams_seeded": 0,
        "roads_seeded": 0,
        "traffic_seeded": 0,
        "constraints_seeded": 0,
        "maintenance_seeded": 0,
        "schedules_seeded": 0,
    }

    if force:
        Schedule.query.delete()
        Constraint.query.delete()
        Traffic.query.delete()
        Maintenance.query.delete()
        Road.query.delete()
        MaintenanceTeam.query.delete()
        db.session.commit()

    # 1. Default admin (migrate legacy 'admin' or old default password to Config.DEFAULT_ADMIN_PASSWORD)
    target_user = Config.DEFAULT_ADMIN_USERNAME
    legacy_admin = Admin.query.filter_by(username="admin").first()
    syam_admin = Admin.query.filter_by(username=target_user).first()
    if legacy_admin and not syam_admin:
        legacy_admin.username = target_user
        legacy_admin.full_name = legacy_admin.full_name or "Syam"
        legacy_admin.set_password(Config.DEFAULT_ADMIN_PASSWORD)
        db.session.flush()
    elif syam_admin:
        if syam_admin.check_password("RoadAdmin@2026") and Config.DEFAULT_ADMIN_PASSWORD != "RoadAdmin@2026":
            syam_admin.set_password(Config.DEFAULT_ADMIN_PASSWORD)
            db.session.flush()
    elif not syam_admin:
        admin = Admin(
            username=target_user,
            full_name="Syam",
            email="syam@roadauthority.gov.in",
            phone="+91 98765 43210",
            role="Road Maintenance Administrator",
            department="Urban Infrastructure & Traffic Planning Division",
            bio="Administrator managing intelligent road maintenance scheduling and traffic disruption minimization.",
        )
        admin.set_password(Config.DEFAULT_ADMIN_PASSWORD)
        db.session.add(admin)
        summary["admin_created"] = True

    # 2. Default optimization settings
    for key, value in DEFAULT_SETTINGS.items():
        if not db.session.get(AppSetting, key):
            db.session.add(AppSetting(key=key, value=value))

    # 3. Maintenance teams
    if MaintenanceTeam.query.count() == 0:
        teams_csv = os.path.join(Config.DATASET_DIR, "maintenance_teams.csv")
        if os.path.exists(teams_csv):
            df_teams = pd.read_csv(teams_csv)
            for _, row in df_teams.iterrows():
                tname = str(row["team_name"]).strip()
                team = MaintenanceTeam(
                    team_id=int(row["team_id"]),
                    team_name=tname,
                    username=tname.lower().replace(" ", "_"),
                    email=f"{tname.lower().replace(' ', '_')}@roadauthority.gov.in",
                    phone=f"+91 90000 000{int(row['team_id']):02d}",
                    role="MAINTENANCE_TEAM",
                    specialization=str(row.get("specialization", "General Maintenance")).strip(),
                    availability_status=str(row["availability_status"]).strip(),
                    is_active=True,
                )
                team.set_password(Config.DEFAULT_TEAM_PASSWORD)
                db.session.add(team)
                summary["teams_seeded"] += 1
            db.session.flush()

    # 4. Roads
    if Road.query.count() == 0:
        roads_csv = os.path.join(Config.DATASET_DIR, "roads.csv")
        if os.path.exists(roads_csv):
            df_roads = pd.read_csv(roads_csv)
            team_names = ["Team Alpha", "Team Beta", "Team Gamma", "Team Delta"]
            for idx, row in df_roads.iterrows():
                is_emergency = str(row["emergency_route"]).strip().lower() in ("yes", "true", "1")
                lat, lng = ROAD_COORDINATES.get(int(row["road_id"]), (12.9716, 77.5946))
                road = Road(
                    road_id=int(row["road_id"]),
                    road_name=str(row["road_name"]).strip(),
                    location=str(row["location"]).strip(),
                    area=str(row["area"]).strip(),
                    road_condition=str(row["road_condition"]).strip(),
                    traffic_level=str(row["traffic_level"]).strip(),
                    priority=str(row["priority"]).strip(),
                    repair_cost=float(row["repair_cost"]),
                    repair_duration=int(row["repair_duration"]),
                    preferred_team=team_names[idx % 3],
                    emergency_route=is_emergency,
                    maintenance_status=str(row["maintenance_status"]).strip(),
                    latitude=lat,
                    longitude=lng,
                )
                db.session.add(road)
                summary["roads_seeded"] += 1
            db.session.flush()

    # 5. Traffic records
    if Traffic.query.count() == 0:
        traffic_csv = os.path.join(Config.DATASET_DIR, "traffic.csv")
        if os.path.exists(traffic_csv):
            df_traffic = pd.read_csv(traffic_csv)
            for _, row in df_traffic.iterrows():
                traffic = Traffic(
                    road_id=int(row["road_id"]),
                    traffic_level=str(row["traffic_level"]).strip(),
                    estimated_disruption=float(row["estimated_disruption"]),
                    time_period=str(row["time_period"]).strip(),
                    alternative_route=str(row.get("alternative_route", "")).strip(),
                    data_source=str(row.get("data_source", "Simulated Sample Data")).strip(),
                )
                db.session.add(traffic)
                summary["traffic_seeded"] += 1

    # 6. Constraints
    if Constraint.query.count() == 0:
        constraints_csv = os.path.join(Config.DATASET_DIR, "constraints.csv")
        if os.path.exists(constraints_csv):
            df_constraints = pd.read_csv(constraints_csv)
            for _, row in df_constraints.iterrows():
                c = Constraint(
                    road_id=int(row["road_id"]),
                    constraint_type=str(row["constraint_type"]).strip(),
                    constraint_value=str(row["constraint_value"]).strip(),
                )
                db.session.add(c)
                summary["constraints_seeded"] += 1

    # 7. Maintenance log records
    if Maintenance.query.count() == 0:
        for road in Road.query.all():
            if road.maintenance_status in ("Scheduled", "In Progress", "Completed"):
                db.session.add(
                    Maintenance(
                        road_id=road.road_id,
                        assigned_team=road.preferred_team or "Team Alpha",
                        repair_cost=road.repair_cost,
                        repair_duration=road.repair_duration,
                        maintenance_status=road.maintenance_status,
                        notes=f"Initial simulated maintenance record for {road.road_name}.",
                    )
                )
                summary["maintenance_seeded"] += 1

    # 8. Initial Schedule records
    if Schedule.query.count() == 0:
        team_alpha = MaintenanceTeam.query.filter_by(team_name="Team Alpha").first()
        team_beta = MaintenanceTeam.query.filter_by(team_name="Team Beta").first()
        road4 = db.session.get(Road, 4)
        road10 = db.session.get(Road, 10)
        if road4:
            db.session.add(
                Schedule(
                    road_id=road4.road_id,
                    team_id=team_alpha.team_id if team_alpha else None,
                    maintenance_date="2026-12-08",
                    start_time="12:00",
                    end_time="16:00",
                    slot_label="Mid-Day (12:00-16:00)",
                    estimated_cost=road4.repair_cost,
                    expected_disruption=58.5,
                    optimization_method="Pre-Seeded Baseline",
                    objective_score=74.2,
                    schedule_status="Approved",
                    explanation=(
                        "Pre-scheduled mid-day window for Station Approach Road (Medium traffic) "
                        "with Team Alpha assigned and detour via Goods Shed Service Road."
                    ),
                )
            )
            summary["schedules_seeded"] += 1
        if road10:
            db.session.add(
                Schedule(
                    road_id=road10.road_id,
                    team_id=team_beta.team_id if team_beta else None,
                    maintenance_date="2026-12-01",
                    start_time="22:00",
                    end_time="01:00",
                    slot_label="Night Off-Peak (22:00-04:00)",
                    estimated_cost=road10.repair_cost,
                    expected_disruption=26.2,
                    optimization_method="Pre-Seeded Baseline",
                    objective_score=38.5,
                    schedule_status="Completed",
                    explanation=(
                        "Completed during Night Off-Peak hours to protect Airport Express Spur "
                        "emergency route access and minimize daytime congestion."
                    ),
                )
            )
            summary["schedules_seeded"] += 1

    # 9. Demo citizen user & sample citizen reports
    demo_user = User.query.filter_by(username="citizen1").first()
    if not demo_user:
        demo_user = User(
            username="citizen1",
            email="citizen1@example.com",
            full_name="Rahul Verma",
            phone="+91 98450 11223",
            role="CITIZEN",
            account_status="Active",
            is_active=True,
        )
        demo_user.set_password("UserPass@2026")
        db.session.add(demo_user)
        db.session.flush()

    if CitizenReport.query.count() == 0:
        team_alpha = MaintenanceTeam.query.filter_by(team_name="Team Alpha").first()
        sample_reports = [
            CitizenReport(
                complaint_id="CMP-2026-0001",
                user_id=demo_user.user_id,
                road_id=1,
                assigned_team_id=team_alpha.team_id if team_alpha else None,
                road_name="MG Road Arterial",
                title="Deep pothole near MG Road Metro Exit",
                location_name="MG Road Central Junction",
                area="Zone A",
                district="Bengaluru Urban",
                state="Karnataka",
                address="MG Road Central Junction, Zone A, Bengaluru Urban, Karnataka",
                issue_type="Pothole",
                severity="Critical",
                priority="Emergency",
                description="Large crater causing slow-moving traffic and two-wheeler hazards during peak hours.",
                latitude=12.9762,
                longitude=77.6062,
                status="Under Review",
                admin_notes="Verified by Zone A inspector; prioritized in QAOA scheduling queue.",
            ),
            CitizenReport(
                complaint_id="CMP-2026-0002",
                user_id=demo_user.user_id,
                road_id=5,
                road_name="Riverfront Bypass",
                title="Waterlogging near East Bridge Approach",
                location_name="Riverfront Bypass Ramp",
                area="Zone C",
                district="Bengaluru Urban",
                state="Karnataka",
                address="Riverfront Bypass Ramp, Zone C, Bengaluru Urban, Karnataka",
                issue_type="Waterlogging",
                severity="High",
                priority="High",
                description="Blocked storm drain accumulating rainwater across the left lane.",
                latitude=12.9592,
                longitude=77.6178,
                status="Pending",
            ),
            CitizenReport(
                complaint_id="CMP-2026-0003",
                user_id=demo_user.user_id,
                road_id=9,
                road_name="Market Square Lane",
                title="Cracked asphalt at Market Square turning",
                location_name="Old City Bazaar Cross",
                area="Zone A",
                district="Bengaluru Urban",
                state="Karnataka",
                address="Old City Bazaar Cross, Zone A, Bengaluru Urban, Karnataka",
                issue_type="Road Cracks",
                severity="Medium",
                priority="Medium",
                description="Uneven surface slowing delivery vans near the market intersection.",
                latitude=12.9671,
                longitude=77.5852,
                status="Pending",
            ),
        ]
        db.session.add_all(sample_reports)
        db.session.flush()

    db.session.commit()
    _backfill_team_accounts_and_complaints()

    # Seed initial citizen welcome notification if empty
    if Notification.query.count() == 0 and demo_user:
        db.session.add(
            Notification(
                user_id=demo_user.user_id,
                target_role="CITIZEN",
                report_id=1,
                title="Complaint CMP-2026-0001 Under Review",
                message="Your complaint on MG Road Arterial is currently Under Review by Zone A inspectors.",
            )
        )
        db.session.commit()

    return summary


if __name__ == "__main__":
    from app import create_app

    app = create_app(auto_seed=False)
    force_reset = "--force" in sys.argv
    with app.app_context():
        result = seed_database(force=force_reset)
        print("Database seeded/migrated successfully:", result)
