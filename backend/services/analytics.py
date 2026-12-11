"""
Analytics and notification service computing live statistics from SQLite.
"""

from sqlalchemy import func
from database.db import db
from database.models import (
    AppSetting,
    CitizenReport,
    Constraint,
    MaintenanceTeam,
    OptimizationRun,
    Road,
    Schedule,
    Traffic,
    User,
)
from quantum.constraints import build_conflict_pairs


def get_settings_dict() -> dict:
    """Return current optimization and system settings as typed values."""
    rows = AppSetting.query.all()
    raw = {r.key: r.value for r in rows}
    return {
        "w1_traffic": float(raw.get("w1_traffic", 1.0)),
        "w2_cost": float(raw.get("w2_cost", 0.5)),
        "w3_priority": float(raw.get("w3_priority", 1.5)),
        "w4_conflict": float(raw.get("w4_conflict", 2.5)),
        "default_budget": float(raw.get("default_budget", 500000)),
        "max_qaoa_roads": int(float(raw.get("max_qaoa_roads", 4))),
        "qaoa_reps": int(float(raw.get("qaoa_reps", 1))),
    }


def get_dashboard_stats() -> dict:
    """Compute summary cards dynamically from the database."""
    roads = Road.query.all()
    total_roads = len(roads)
    requiring_maintenance = sum(
        1 for r in roads if r.maintenance_status != "Completed"
    )
    pending_maintenance = sum(
        1 for r in roads if r.maintenance_status == "Pending"
    )
    scheduled_maintenance = sum(
        1 for r in roads if r.maintenance_status == "Scheduled"
    )
    in_progress_maintenance = sum(
        1 for r in roads if r.maintenance_status == "In Progress"
    )
    completed_maintenance = sum(
        1 for r in roads if r.maintenance_status == "Completed"
    )
    high_priority_roads = sum(
        1 for r in roads if r.priority in ("High", "Emergency") and r.maintenance_status != "Completed"
    )
    total_estimated_cost = sum(
        float(r.repair_cost) for r in roads if r.maintenance_status != "Completed"
    )
    available_teams = MaintenanceTeam.query.filter_by(availability_status="Available").count()
    total_teams = MaintenanceTeam.query.count()

    return {
        "total_roads": total_roads,
        "roads_requiring_maintenance": requiring_maintenance,
        "pending_maintenance": pending_maintenance,
        "scheduled_maintenance": scheduled_maintenance,
        "in_progress_maintenance": in_progress_maintenance,
        "completed_maintenance": completed_maintenance,
        "high_priority_roads": high_priority_roads,
        "total_estimated_cost": round(total_estimated_cost, 2),
        "available_teams": available_teams,
        "total_teams": total_teams,
    }


def get_dashboard_charts() -> dict:
    """Compute chart distributions and latest Classical vs Quantum comparison."""
    condition_order = ["Good", "Moderate", "Poor", "Critical"]
    traffic_order = ["Low", "Medium", "High"]
    status_order = ["Pending", "Scheduled", "In Progress", "Completed"]
    priority_order = ["Low", "Medium", "High", "Emergency"]

    cond_counts = dict(
        db.session.query(Road.road_condition, func.count(Road.road_id))
        .group_by(Road.road_condition)
        .all()
    )
    traf_counts = dict(
        db.session.query(Road.traffic_level, func.count(Road.road_id))
        .group_by(Road.traffic_level)
        .all()
    )
    stat_counts = dict(
        db.session.query(Road.maintenance_status, func.count(Road.road_id))
        .group_by(Road.maintenance_status)
        .all()
    )
    prio_counts = dict(
        db.session.query(Road.priority, func.count(Road.road_id))
        .group_by(Road.priority)
        .all()
    )

    latest_classical = (
        OptimizationRun.query.filter(OptimizationRun.algorithm.ilike("%Classical%"))
        .order_by(OptimizationRun.created_at.desc())
        .first()
    )
    latest_quantum = (
        OptimizationRun.query.filter(OptimizationRun.algorithm.ilike("%QAOA%"))
        .order_by(OptimizationRun.created_at.desc())
        .first()
    )

    return {
        "condition_distribution": {
            "labels": condition_order,
            "values": [int(cond_counts.get(k, 0)) for k in condition_order],
        },
        "traffic_distribution": {
            "labels": traffic_order,
            "values": [int(traf_counts.get(k, 0)) for k in traffic_order],
        },
        "status_distribution": {
            "labels": status_order,
            "values": [int(stat_counts.get(k, 0)) for k in status_order],
        },
        "priority_distribution": {
            "labels": priority_order,
            "values": [int(prio_counts.get(k, 0)) for k in priority_order],
        },
        "optimization_comparison": {
            "classical": latest_classical.to_dict() if latest_classical else None,
            "quantum": latest_quantum.to_dict() if latest_quantum else None,
        },
    }


def get_notifications() -> list:
    """Build real-time operational alerts from database state."""
    notifications = []
    settings = get_settings_dict()
    budget = settings["default_budget"]

    # 1. High-priority / Emergency pending road alerts
    urgent_roads = Road.query.filter(
        Road.priority.in_(["Emergency", "High"]),
        Road.maintenance_status != "Completed",
    ).all()
    for road in urgent_roads[:5]:
        level = "danger" if road.priority == "Emergency" or road.road_condition == "Critical" else "warning"
        notifications.append(
            {
                "type": level,
                "category": "High-Priority Road Alert",
                "title": f"{road.road_name} ({road.priority})",
                "message": (
                    f"{road.road_condition} condition at {road.location}; "
                    f"status is {road.maintenance_status}."
                ),
            }
        )

    # 2. Budget limit warning
    pending_cost = sum(
        float(r.repair_cost)
        for r in Road.query.filter(Road.maintenance_status != "Completed").all()
    )
    if pending_cost > budget:
        notifications.append(
            {
                "type": "warning",
                "category": "Budget Limit Warning",
                "title": "Pending Repairs Exceed Default Budget",
                "message": (
                    f"Total remaining repair cost (INR {pending_cost:,.0f}) exceeds configured "
                    f"budget (INR {budget:,.0f}). Phased scheduling is recommended."
                ),
            }
        )

    # 3. Upcoming maintenance alerts
    active_schedules = (
        Schedule.query.filter(Schedule.schedule_status.in_(["Recommended", "Approved", "In Progress"]))
        .order_by(Schedule.maintenance_date.asc())
        .all()
    )
    for sched in active_schedules[:4]:
        notifications.append(
            {
                "type": "info",
                "category": "Upcoming Maintenance",
                "title": f"{sched.road.road_name if sched.road else 'Road'} on {sched.maintenance_date}",
                "message": (
                    f"Slot {sched.start_time}-{sched.end_time} | Team: "
                    f"{sched.team.team_name if sched.team else 'Unassigned'} | Status: {sched.schedule_status}"
                ),
            }
        )

    # 4. Scheduling conflict warnings across active schedules
    constraints_list = [c.to_dict() for c in Constraint.query.all()]
    conflict_pairs = build_conflict_pairs(constraints_list)
    by_slot = {}
    for sched in active_schedules:
        key = (sched.maintenance_date, sched.start_time)
        by_slot.setdefault(key, []).append(sched)

    for (m_date, s_time), group in by_slot.items():
        # Team double-booking check
        seen_teams = {}
        for s in group:
            if s.team_id:
                if s.team_id in seen_teams:
                    notifications.append(
                        {
                            "type": "danger",
                            "category": "Scheduling Conflict Warning",
                            "title": f"Team Overlap on {m_date} ({s_time})",
                            "message": (
                                f"{s.team.team_name} is assigned to both "
                                f"{seen_teams[s.team_id].road.road_name} and {s.road.road_name}."
                            ),
                        }
                    )
                seen_teams[s.team_id] = s

        # Conflicting road closure check
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                pair = (min(group[i].road_id, group[j].road_id), max(group[i].road_id, group[j].road_id))
                if pair in conflict_pairs:
                    notifications.append(
                        {
                            "type": "danger",
                            "category": "Scheduling Conflict Warning",
                            "title": f"Conflicting Closure on {m_date} ({s_time})",
                            "message": (
                                f"{group[i].road.road_name} and {group[j].road.road_name} "
                                "have a conflict constraint and overlap."
                            ),
                        }
                    )

    # 5. Completed maintenance notifications
    completed = Road.query.filter_by(maintenance_status="Completed").all()
    for road in completed[:3]:
        notifications.append(
            {
                "type": "success",
                "category": "Completed Maintenance",
                "title": f"{road.road_name} Completed",
                "message": f"Maintenance at {road.location} marked Completed (INR {road.repair_cost:,.0f}).",
            }
        )

    # 6. Citizen user report notifications
    open_citizen_reports = (
        CitizenReport.query.filter(CitizenReport.status.in_(["Submitted", "Under Review"]))
        .order_by(CitizenReport.created_at.desc())
        .limit(4)
        .all()
    )
    for rep in open_citizen_reports:
        notifications.append(
            {
                "type": "danger" if rep.severity == "Critical" else "warning",
                "category": "Citizen User Report",
                "title": f"{rep.title} ({rep.severity})",
                "message": (
                    f"Reported by {rep.user.full_name if rep.user else 'Citizen'} at "
                    f"{rep.location_name} [{rep.status}]."
                ),
            }
        )

    return notifications
