import json
from datetime import datetime, timezone
from database.db import db
from services.security import hash_password, verify_password


def utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Admin(db.Model):
    __tablename__ = "admin"

    admin_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    full_name = db.Column(db.String(120), default="Syam", nullable=False)
    email = db.Column(db.String(150), default="syam@roadauthority.gov.in", nullable=False)
    phone = db.Column(db.String(40), default="+91 98765 43210", nullable=False)
    role = db.Column(db.String(120), default="Road Maintenance Administrator", nullable=False)
    department = db.Column(
        db.String(150),
        default="Urban Infrastructure & Traffic Planning Division",
        nullable=False,
    )
    bio = db.Column(
        db.Text,
        default="Administrator managing intelligent road maintenance scheduling and traffic disruption minimization.",
        nullable=False,
    )
    two_factor_enabled = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    def set_password(self, password: str) -> None:
        self.password_hash = hash_password(password)

    def check_password(self, password: str) -> bool:
        return verify_password(self.password_hash, password)

    def to_dict(self):
        return {
            "admin_id": self.admin_id,
            "username": self.username,
            "full_name": self.full_name,
            "email": self.email,
            "phone": self.phone,
            "role": self.role,
            "access_role": "ADMIN",
            "department": self.department,
            "bio": self.bio,
            "two_factor_enabled": self.two_factor_enabled,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class MaintenanceTeam(db.Model):
    __tablename__ = "maintenance_teams"

    team_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    team_name = db.Column(db.String(100), unique=True, nullable=False)
    username = db.Column(db.String(80), unique=True, nullable=True, index=True)
    email = db.Column(db.String(150), nullable=True)
    phone = db.Column(db.String(40), nullable=True)
    password_hash = db.Column(db.String(256), nullable=True)
    role = db.Column(db.String(30), default="MAINTENANCE_TEAM", nullable=False)
    specialization = db.Column(db.String(150), default="General Road Maintenance")
    availability_status = db.Column(db.String(30), default="Available", nullable=False, index=True)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    last_login_at = db.Column(db.DateTime, nullable=True)

    schedules = db.relationship("Schedule", back_populates="team", lazy=True)
    assigned_reports = db.relationship("CitizenReport", back_populates="assigned_team", lazy=True)

    def set_password(self, password: str) -> None:
        self.password_hash = hash_password(password)

    def check_password(self, password: str) -> bool:
        return verify_password(self.password_hash or "", password)

    def to_dict(self):
        return {
            "team_id": self.team_id,
            "team_name": self.team_name,
            "username": self.username or "",
            "email": self.email or "",
            "phone": self.phone or "",
            "role": self.role,
            "specialization": self.specialization,
            "availability_status": self.availability_status,
            "is_active": self.is_active,
            "last_login_at": self.last_login_at.isoformat() if self.last_login_at else None,
        }


class Road(db.Model):
    __tablename__ = "roads"

    road_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    road_name = db.Column(db.String(150), nullable=False, index=True)
    location = db.Column(db.String(150), nullable=False)
    area = db.Column(db.String(100), nullable=False, index=True)
    road_condition = db.Column(db.String(30), nullable=False, index=True)  # Good, Moderate, Poor, Critical
    traffic_level = db.Column(db.String(20), nullable=False, index=True)   # Low, Medium, High
    priority = db.Column(db.String(20), nullable=False, index=True)        # Low, Medium, High, Emergency
    repair_cost = db.Column(db.Float, nullable=False)
    repair_duration = db.Column(db.Integer, nullable=False)  # in hours
    preferred_team = db.Column(db.String(100), nullable=True)
    emergency_route = db.Column(db.Boolean, default=False, nullable=False, index=True)
    maintenance_status = db.Column(db.String(30), default="Pending", nullable=False, index=True)
    latitude = db.Column(db.Float, default=12.9716, nullable=False)
    longitude = db.Column(db.Float, default=77.5946, nullable=False)
    is_archived = db.Column(db.Boolean, default=False, nullable=False)

    maintenance_records = db.relationship(
        "Maintenance", back_populates="road", cascade="all, delete-orphan", lazy=True
    )
    traffic_records = db.relationship(
        "Traffic", back_populates="road", cascade="all, delete-orphan", lazy=True
    )
    constraints = db.relationship(
        "Constraint", back_populates="road", cascade="all, delete-orphan", lazy=True
    )
    schedules = db.relationship(
        "Schedule", back_populates="road", cascade="all, delete-orphan", lazy=True
    )
    citizen_reports = db.relationship(
        "CitizenReport", back_populates="road", lazy=True
    )

    def to_dict(self):
        return {
            "road_id": self.road_id,
            "road_name": self.road_name,
            "location": self.location,
            "area": self.area,
            "road_condition": self.road_condition,
            "traffic_level": self.traffic_level,
            "priority": self.priority,
            "repair_cost": self.repair_cost,
            "repair_duration": self.repair_duration,
            "preferred_team": self.preferred_team or "Unassigned",
            "emergency_route": self.emergency_route,
            "emergency_route_label": "Yes" if self.emergency_route else "No",
            "maintenance_status": self.maintenance_status,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "is_archived": self.is_archived,
        }


class User(db.Model):
    __tablename__ = "users"

    user_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    email = db.Column(db.String(150), unique=True, nullable=False, index=True)
    full_name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(40), nullable=True)
    address = db.Column(db.String(250), nullable=True)
    bio = db.Column(db.Text, nullable=True)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(30), default="CITIZEN", nullable=False)
    account_status = db.Column(db.String(30), default="Active", nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    reset_token_hash = db.Column(db.String(256), nullable=True)
    reset_token_expires_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    updated_at = db.Column(db.DateTime, default=utc_now, onupdate=utc_now, nullable=True)
    last_login_at = db.Column(db.DateTime, nullable=True)

    reports = db.relationship(
        "CitizenReport", back_populates="user", cascade="all, delete-orphan", lazy=True
    )
    location_sessions = db.relationship(
        "LocationSharingSession", back_populates="user", cascade="all, delete-orphan", lazy=True
    )

    def set_password(self, password: str) -> None:
        self.password_hash = hash_password(password)

    def check_password(self, password: str) -> bool:
        return verify_password(self.password_hash, password)

    def to_dict(self):
        return {
            "user_id": self.user_id,
            "username": self.username,
            "email": self.email,
            "full_name": self.full_name,
            "phone": self.phone or "",
            "address": self.address or "",
            "bio": self.bio or "",
            "role": self.role,
            "account_status": self.account_status,
            "is_active": self.is_active,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "last_login_at": self.last_login_at.isoformat() if self.last_login_at else None,
            "report_count": len(self.reports) if self.reports is not None else 0,
        }


class CitizenReport(db.Model):
    __tablename__ = "citizen_reports"

    report_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    complaint_id = db.Column(db.String(40), unique=True, nullable=True, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True)
    road_id = db.Column(db.Integer, db.ForeignKey("roads.road_id", ondelete="SET NULL"), nullable=True, index=True)
    assigned_team_id = db.Column(
        db.Integer, db.ForeignKey("maintenance_teams.team_id", ondelete="SET NULL"), nullable=True, index=True
    )
    road_name = db.Column(db.String(150), nullable=True)
    title = db.Column(db.String(150), nullable=False)
    location_name = db.Column(db.String(150), nullable=False)
    area = db.Column(db.String(100), nullable=False, default="Zone A")
    district = db.Column(db.String(100), nullable=False, default="Bengaluru Urban")
    state = db.Column(db.String(100), nullable=False, default="Karnataka")
    address = db.Column(db.String(255), nullable=True)
    issue_type = db.Column(db.String(60), nullable=False)
    severity = db.Column(db.String(20), nullable=False, index=True)  # Low, Medium, High, Critical
    priority = db.Column(db.String(20), nullable=False, default="Medium", index=True)  # Low, Medium, High, Emergency
    description = db.Column(db.Text, nullable=False)
    remarks = db.Column(db.Text, nullable=True)
    photo_paths = db.Column(db.Text, nullable=True)  # JSON array of uploaded filenames
    latitude = db.Column(db.Float, nullable=False)
    longitude = db.Column(db.Float, nullable=False)
    status = db.Column(db.String(30), default="Pending", nullable=False, index=True)
    admin_notes = db.Column(db.Text, nullable=True)
    is_duplicate_of = db.Column(db.Integer, nullable=True)
    is_archived = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    updated_at = db.Column(db.DateTime, default=utc_now, onupdate=utc_now, nullable=True)

    user = db.relationship("User", back_populates="reports")
    road = db.relationship("Road", back_populates="citizen_reports")
    assigned_team = db.relationship("MaintenanceTeam", back_populates="assigned_reports")
    updates = db.relationship(
        "ReportUpdate", back_populates="report", cascade="all, delete-orphan", lazy=True, order_by="ReportUpdate.created_at.asc()"
    )
    proofs = db.relationship(
        "MaintenanceProof", back_populates="report", cascade="all, delete-orphan", lazy=True
    )

    def get_photo_list(self):
        if not self.photo_paths:
            return []
        try:
            parsed = json.loads(self.photo_paths)
            return parsed if isinstance(parsed, list) else []
        except Exception:
            return []

    def to_dict(self, include_details: bool = False):
        photos = self.get_photo_list()
        data = {
            "report_id": self.report_id,
            "complaint_id": self.complaint_id or f"CMP-2026-{self.report_id:04d}",
            "user_id": self.user_id,
            "reporter_username": self.user.username if self.user else None,
            "reporter_name": self.user.full_name if self.user else None,
            "reporter_email": self.user.email if self.user else None,
            "reporter_phone": self.user.phone if self.user else None,
            "road_id": self.road_id,
            "road_name": self.road_name or (self.road.road_name if self.road else self.location_name),
            "assigned_team_id": self.assigned_team_id,
            "assigned_team_name": self.assigned_team.team_name if self.assigned_team else None,
            "title": self.title,
            "location_name": self.location_name,
            "area": self.area,
            "district": self.district,
            "state": self.state,
            "address": self.address or f"{self.location_name}, {self.area}, {self.district}",
            "issue_type": self.issue_type,
            "problem_type": self.issue_type,
            "severity": self.severity,
            "priority": self.priority,
            "description": self.description,
            "remarks": self.remarks or "",
            "photo_paths": photos,
            "photo_urls": [f"/api/uploads/complaints/{p}" for p in photos],
            "latitude": self.latitude,
            "longitude": self.longitude,
            "status": self.status,
            "admin_notes": self.admin_notes or "",
            "admin_remarks": self.admin_notes or "",
            "is_duplicate_of": self.is_duplicate_of,
            "is_archived": self.is_archived,
            "submitted_at": self.created_at.isoformat() if self.created_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
        if include_details:
            data["updates"] = [u.to_dict() for u in self.updates]
            data["proofs"] = [p.to_dict() for p in self.proofs]
        return data


class ReportUpdate(db.Model):
    __tablename__ = "report_updates"

    update_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    report_id = db.Column(
        db.Integer, db.ForeignKey("citizen_reports.report_id", ondelete="CASCADE"), nullable=False, index=True
    )
    status = db.Column(db.String(30), nullable=False)
    remarks = db.Column(db.Text, nullable=True)
    updated_by = db.Column(db.String(100), nullable=False)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    report = db.relationship("CitizenReport", back_populates="updates")

    def to_dict(self):
        return {
            "update_id": self.update_id,
            "report_id": self.report_id,
            "status": self.status,
            "remarks": self.remarks or "",
            "updated_by": self.updated_by,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class LocationSharingSession(db.Model):
    __tablename__ = "location_sharing_sessions"

    session_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True)
    report_id = db.Column(
        db.Integer, db.ForeignKey("citizen_reports.report_id", ondelete="SET NULL"), nullable=True, index=True
    )
    consent_status = db.Column(db.Boolean, default=False, nullable=False)
    sharing_status = db.Column(db.String(30), default="Active", nullable=False, index=True)  # Active, Stopped, Expired, Disabled by Admin
    started_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    ended_at = db.Column(db.DateTime, nullable=True)
    expires_at = db.Column(db.DateTime, nullable=True)
    last_updated_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    latest_latitude = db.Column(db.Float, nullable=True)
    latest_longitude = db.Column(db.Float, nullable=True)
    latest_accuracy = db.Column(db.Float, nullable=True)
    disabled_reason = db.Column(db.String(250), nullable=True)

    user = db.relationship("User", back_populates="location_sessions")
    report = db.relationship("CitizenReport", lazy=True)
    live_points = db.relationship(
        "LiveLocation", back_populates="session", cascade="all, delete-orphan", lazy=True
    )

    def to_dict(self):
        return {
            "session_id": self.session_id,
            "user_id": self.user_id,
            "citizen_name": self.user.full_name if self.user else None,
            "citizen_username": self.user.username if self.user else None,
            "report_id": self.report_id,
            "complaint_id": self.report.complaint_id if self.report else None,
            "consent_status": self.consent_status,
            "sharing_status": self.sharing_status,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "ended_at": self.ended_at.isoformat() if self.ended_at else None,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "last_updated_at": self.last_updated_at.isoformat() if self.last_updated_at else None,
            "latest_latitude": self.latest_latitude,
            "latest_longitude": self.latest_longitude,
            "latest_accuracy": self.latest_accuracy,
            "disabled_reason": self.disabled_reason or "",
        }


class LiveLocation(db.Model):
    __tablename__ = "live_locations"

    location_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    session_id = db.Column(
        db.Integer, db.ForeignKey("location_sharing_sessions.session_id", ondelete="CASCADE"), nullable=False, index=True
    )
    latitude = db.Column(db.Float, nullable=False)
    longitude = db.Column(db.Float, nullable=False)
    accuracy = db.Column(db.Float, nullable=True)
    recorded_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    session = db.relationship("LocationSharingSession", back_populates="live_points")

    def to_dict(self):
        return {
            "location_id": self.location_id,
            "session_id": self.session_id,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "accuracy": self.accuracy,
            "recorded_at": self.recorded_at.isoformat() if self.recorded_at else None,
        }


class Notification(db.Model):
    __tablename__ = "notifications"

    notification_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=True, index=True)
    team_id = db.Column(db.Integer, db.ForeignKey("maintenance_teams.team_id", ondelete="CASCADE"), nullable=True, index=True)
    report_id = db.Column(
        db.Integer, db.ForeignKey("citizen_reports.report_id", ondelete="SET NULL"), nullable=True, index=True
    )
    target_role = db.Column(db.String(30), default="CITIZEN", nullable=False, index=True)  # CITIZEN, ADMIN, MAINTENANCE_TEAM
    title = db.Column(db.String(150), nullable=False)
    message = db.Column(db.Text, nullable=False)
    is_read = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    def to_dict(self):
        return {
            "notification_id": self.notification_id,
            "user_id": self.user_id,
            "team_id": self.team_id,
            "report_id": self.report_id,
            "target_role": self.target_role,
            "title": self.title,
            "message": self.message,
            "is_read": self.is_read,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class MaintenanceProof(db.Model):
    __tablename__ = "maintenance_proof"

    proof_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    report_id = db.Column(
        db.Integer, db.ForeignKey("citizen_reports.report_id", ondelete="CASCADE"), nullable=True, index=True
    )
    road_id = db.Column(db.Integer, db.ForeignKey("roads.road_id", ondelete="SET NULL"), nullable=True, index=True)
    team_id = db.Column(db.Integer, db.ForeignKey("maintenance_teams.team_id", ondelete="SET NULL"), nullable=True)
    photo_path = db.Column(db.String(255), nullable=False)
    completion_remarks = db.Column(db.Text, nullable=True)
    uploaded_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    report = db.relationship("CitizenReport", back_populates="proofs")

    def to_dict(self):
        return {
            "proof_id": self.proof_id,
            "report_id": self.report_id,
            "road_id": self.road_id,
            "team_id": self.team_id,
            "photo_path": self.photo_path,
            "photo_url": f"/api/uploads/proofs/{self.photo_path}",
            "completion_remarks": self.completion_remarks or "",
            "uploaded_at": self.uploaded_at.isoformat() if self.uploaded_at else None,
        }


class AdminAuditLog(db.Model):
    __tablename__ = "admin_audit_logs"

    log_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    admin_id = db.Column(db.Integer, db.ForeignKey("admin.admin_id", ondelete="SET NULL"), nullable=True, index=True)
    action = db.Column(db.String(80), nullable=False, index=True)
    affected_table = db.Column(db.String(80), nullable=False)
    affected_record_id = db.Column(db.String(60), nullable=False)
    description = db.Column(db.Text, nullable=False)
    timestamp = db.Column(db.DateTime, default=utc_now, nullable=False)

    def to_dict(self):
        return {
            "log_id": self.log_id,
            "admin_id": self.admin_id,
            "action": self.action,
            "affected_table": self.affected_table,
            "affected_record_id": self.affected_record_id,
            "description": self.description,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
        }


class SecurityLog(db.Model):
    __tablename__ = "security_logs"

    log_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, nullable=True, index=True)
    actor_role = db.Column(db.String(30), default="CITIZEN", nullable=False)
    actor_identifier = db.Column(db.String(120), nullable=True)
    event_type = db.Column(db.String(80), nullable=False, index=True)
    ip_address = db.Column(db.String(45), nullable=True)
    timestamp = db.Column(db.DateTime, default=utc_now, nullable=False)
    result = db.Column(db.String(150), nullable=False)

    def to_dict(self):
        return {
            "log_id": self.log_id,
            "user_id": self.user_id,
            "actor_role": self.actor_role,
            "actor_identifier": self.actor_identifier or "",
            "event_type": self.event_type,
            "ip_address": self.ip_address or "",
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
            "result": self.result,
        }


class BackupLog(db.Model):
    __tablename__ = "backup_logs"

    backup_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    backup_type = db.Column(db.String(40), nullable=False)  # Manual, Pre-Restore Safety
    file_location = db.Column(db.String(255), nullable=False)
    backup_status = db.Column(db.String(40), nullable=False)
    file_size_bytes = db.Column(db.Integer, default=0, nullable=False)
    created_by = db.Column(db.String(80), nullable=True)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    def to_dict(self):
        return {
            "backup_id": self.backup_id,
            "backup_type": self.backup_type,
            "file_name": self.file_location.replace("\\", "/").split("/")[-1],
            "backup_status": self.backup_status,
            "file_size_bytes": self.file_size_bytes,
            "created_by": self.created_by or "syam",
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Maintenance(db.Model):
    __tablename__ = "maintenance"

    maintenance_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    road_id = db.Column(db.Integer, db.ForeignKey("roads.road_id", ondelete="CASCADE"), nullable=False, index=True)
    assigned_team = db.Column(db.String(100), nullable=False)
    repair_cost = db.Column(db.Float, nullable=False)
    repair_duration = db.Column(db.Integer, nullable=False)
    maintenance_status = db.Column(db.String(30), default="Pending", nullable=False, index=True)
    notes = db.Column(db.Text, nullable=True)
    is_archived = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    road = db.relationship("Road", back_populates="maintenance_records")

    def to_dict(self):
        return {
            "maintenance_id": self.maintenance_id,
            "road_id": self.road_id,
            "road_name": self.road.road_name if self.road else None,
            "location": self.road.location if self.road else None,
            "priority": self.road.priority if self.road else None,
            "assigned_team": self.assigned_team,
            "repair_cost": self.repair_cost,
            "repair_duration": self.repair_duration,
            "maintenance_status": self.maintenance_status,
            "notes": self.notes or "",
            "is_archived": self.is_archived,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Traffic(db.Model):
    __tablename__ = "traffic"

    traffic_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    road_id = db.Column(db.Integer, db.ForeignKey("roads.road_id", ondelete="CASCADE"), nullable=False, index=True)
    traffic_level = db.Column(db.String(20), nullable=False, index=True)
    estimated_disruption = db.Column(db.Float, nullable=False)
    time_period = db.Column(db.String(60), nullable=False)
    alternative_route = db.Column(db.String(200), nullable=True)
    data_source = db.Column(db.String(100), default="Simulated Sample Data", nullable=False)
    recorded_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    road = db.relationship("Road", back_populates="traffic_records")

    def to_dict(self):
        return {
            "traffic_id": self.traffic_id,
            "road_id": self.road_id,
            "road_name": self.road.road_name if self.road else None,
            "location": self.road.location if self.road else None,
            "area": self.road.area if self.road else None,
            "emergency_route": self.road.emergency_route if self.road else False,
            "traffic_level": self.traffic_level,
            "estimated_disruption": self.estimated_disruption,
            "time_period": self.time_period,
            "alternative_route": self.alternative_route or "No detour recorded",
            "data_source": self.data_source,
            "recorded_at": self.recorded_at.isoformat() if self.recorded_at else None,
        }


class Constraint(db.Model):
    __tablename__ = "constraints"

    constraint_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    road_id = db.Column(db.Integer, db.ForeignKey("roads.road_id", ondelete="CASCADE"), nullable=False, index=True)
    constraint_type = db.Column(db.String(50), nullable=False, index=True)
    constraint_value = db.Column(db.String(100), nullable=False)

    road = db.relationship("Road", back_populates="constraints")

    def to_dict(self):
        return {
            "constraint_id": self.constraint_id,
            "road_id": self.road_id,
            "road_name": self.road.road_name if self.road else None,
            "constraint_type": self.constraint_type,
            "constraint_value": self.constraint_value,
        }


class Schedule(db.Model):
    __tablename__ = "schedules"

    schedule_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    road_id = db.Column(db.Integer, db.ForeignKey("roads.road_id", ondelete="CASCADE"), nullable=False, index=True)
    team_id = db.Column(db.Integer, db.ForeignKey("maintenance_teams.team_id", ondelete="SET NULL"), nullable=True, index=True)
    maintenance_date = db.Column(db.String(20), nullable=False, index=True)
    start_time = db.Column(db.String(10), nullable=False)
    end_time = db.Column(db.String(10), nullable=False)
    slot_label = db.Column(db.String(60), nullable=True)
    estimated_cost = db.Column(db.Float, nullable=False)
    expected_disruption = db.Column(db.Float, nullable=False)
    optimization_method = db.Column(db.String(40), nullable=False, default="Classical")
    objective_score = db.Column(db.Float, nullable=False, default=0.0)
    schedule_status = db.Column(db.String(30), nullable=False, default="Recommended", index=True)
    explanation = db.Column(db.Text, nullable=True)
    is_archived = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    road = db.relationship("Road", back_populates="schedules")
    team = db.relationship("MaintenanceTeam", back_populates="schedules")

    def to_dict(self):
        return {
            "schedule_id": self.schedule_id,
            "road_id": self.road_id,
            "road_name": self.road.road_name if self.road else None,
            "location": self.road.location if self.road else None,
            "priority": self.road.priority if self.road else None,
            "traffic_level": self.road.traffic_level if self.road else None,
            "road_condition": self.road.road_condition if self.road else None,
            "emergency_route": self.road.emergency_route if self.road else False,
            "team_id": self.team_id,
            "assigned_team": self.team.team_name if self.team else "Unassigned",
            "maintenance_date": self.maintenance_date,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "slot_label": self.slot_label or "",
            "estimated_cost": self.estimated_cost,
            "expected_disruption": self.expected_disruption,
            "optimization_method": self.optimization_method,
            "objective_score": self.objective_score,
            "schedule_status": self.schedule_status,
            "explanation": self.explanation or "",
            "is_archived": self.is_archived,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class OptimizationRun(db.Model):
    __tablename__ = "optimization_runs"

    run_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    algorithm = db.Column(db.String(50), nullable=False, index=True)
    objective_score = db.Column(db.Float, nullable=False)
    execution_time = db.Column(db.Float, nullable=False)
    total_cost = db.Column(db.Float, nullable=False)
    total_disruption = db.Column(db.Float, nullable=False)
    priority_penalty = db.Column(db.Float, default=0.0, nullable=False)
    conflict_penalty = db.Column(db.Float, default=0.0, nullable=False)
    conflict_count = db.Column(db.Integer, default=0, nullable=False)
    constraint_violations = db.Column(db.Integer, default=0, nullable=False)
    feasibility_status = db.Column(db.String(40), nullable=False)
    details_json = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    def to_dict(self):
        return {
            "run_id": self.run_id,
            "algorithm": self.algorithm,
            "objective_score": self.objective_score,
            "execution_time": self.execution_time,
            "total_cost": self.total_cost,
            "total_disruption": self.total_disruption,
            "priority_penalty": self.priority_penalty,
            "conflict_penalty": self.conflict_penalty,
            "conflict_count": self.conflict_count,
            "constraint_violations": self.constraint_violations,
            "feasibility_status": self.feasibility_status,
            "details_json": self.details_json,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class AppSetting(db.Model):
    __tablename__ = "app_settings"

    key = db.Column(db.String(80), primary_key=True)
    value = db.Column(db.String(255), nullable=False)
    updated_at = db.Column(db.DateTime, default=utc_now, onupdate=utc_now, nullable=False)

    def to_dict(self):
        return {"key": self.key, "value": self.value}


class EmailOTP(db.Model):
    __tablename__ = "email_otps"

    otp_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    email = db.Column(db.String(150), nullable=False, index=True)
    purpose = db.Column(db.String(40), default="CITIZEN_REGISTER", nullable=False)
    otp_hash = db.Column(db.String(256), nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    attempts = db.Column(db.Integer, default=0, nullable=False)
    is_used = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)
