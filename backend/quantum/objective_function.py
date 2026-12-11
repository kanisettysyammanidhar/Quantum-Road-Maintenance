"""
Objective function and explainable scheduling generator for Road Maintenance Optimization.

Objective Formula:
    Total Objective Cost =
        W1 * Traffic Disruption Cost
      + W2 * Maintenance Cost
      + W3 * Priority Delay Penalty
      + W4 * Scheduling Conflict Penalty
"""

from typing import Dict, List
from quantum.constraints import validate_schedule


TRAFFIC_BASE_SCORE = {
    "Low": 25.0,
    "Medium": 55.0,
    "High": 90.0,
}

PRIORITY_WEIGHT = {
    "Low": 5.0,
    "Medium": 12.0,
    "High": 25.0,
    "Emergency": 42.0,
}

CONDITION_WEIGHT = {
    "Good": 0.0,
    "Moderate": 4.0,
    "Poor": 10.0,
    "Critical": 18.0,
}


def compute_road_slot_disruption(road: Dict, slot: Dict) -> float:
    """Compute expected traffic disruption score for repairing `road` during `slot`."""
    base = float(road.get("estimated_disruption") or TRAFFIC_BASE_SCORE.get(road.get("traffic_level", "Medium"), 55.0))
    return round(base * float(slot["traffic_factor"]), 2)


def compute_priority_delay(road: Dict, slot: Dict) -> float:
    """Compute delay penalty when a high-priority/critical road is scheduled later."""
    p_w = PRIORITY_WEIGHT.get(road.get("priority", "Medium"), 12.0)
    c_w = CONDITION_WEIGHT.get(road.get("road_condition", "Moderate"), 4.0)
    return round((p_w + c_w) * float(slot["time_order"]), 2)


def evaluate_schedule(
    assignments: Dict[int, int],
    roads: List[Dict],
    slots: List[Dict],
    available_teams: List[Dict],
    conflict_pairs: set,
    budget: float,
    weights: Dict[str, float],
    require_all_scheduled: bool = True,
) -> Dict:
    """
    Evaluate total objective score and all sub-metrics for a given road->slot assignment.
    """
    w1 = float(weights.get("w1_traffic", 1.0))
    w2 = float(weights.get("w2_cost", 0.5))
    w3 = float(weights.get("w3_priority", 1.5))
    w4 = float(weights.get("w4_conflict", 2.5))

    roads_by_id = {r["road_id"]: r for r in roads}
    slots_by_idx = {s["slot_index"]: s for s in slots}

    validation = validate_schedule(
        assignments=assignments,
        roads=roads,
        slots=slots,
        available_teams=available_teams,
        conflict_pairs=conflict_pairs,
        budget=budget,
        require_all_scheduled=require_all_scheduled,
    )

    traffic_disruption_total = 0.0
    maintenance_cost_scaled = 0.0
    priority_delay_total = 0.0

    for road in roads:
        r_id = road["road_id"]
        s_idx = assignments.get(r_id)
        if s_idx is not None and s_idx in slots_by_idx:
            slot = slots_by_idx[s_idx]
            traffic_disruption_total += compute_road_slot_disruption(road, slot)
            maintenance_cost_scaled += float(road["repair_cost"]) / 1000.0
            priority_delay_total += compute_priority_delay(road, slot)
        else:
            # Penalty for leaving a road unscheduled (higher for emergency/critical roads)
            p_w = PRIORITY_WEIGHT.get(road.get("priority", "Medium"), 12.0)
            c_w = CONDITION_WEIGHT.get(road.get("road_condition", "Moderate"), 4.0)
            priority_delay_total += (p_w + c_w) * (len(slots) + 4)

    # Conflict penalty covers road closure conflicts, emergency route overlaps,
    # team capacity overflows, duration mismatches, and budget excess.
    conflict_units = validation["conflict_count"]
    non_conflict_violations = max(0, validation["constraint_violations"] - conflict_units)
    raw_conflict_penalty = (conflict_units * 80.0) + (non_conflict_violations * 120.0)

    if validation["total_cost"] > budget:
        raw_conflict_penalty += (validation["total_cost"] - budget) / 500.0

    objective_score = (
        w1 * traffic_disruption_total
        + w2 * maintenance_cost_scaled
        + w3 * priority_delay_total
        + w4 * raw_conflict_penalty
    )

    return {
        "objective_score": round(objective_score, 2),
        "total_disruption": round(traffic_disruption_total, 2),
        "total_cost": validation["total_cost"],
        "maintenance_cost_scaled": round(maintenance_cost_scaled, 2),
        "priority_penalty": round(priority_delay_total, 2),
        "conflict_penalty": round(raw_conflict_penalty, 2),
        "conflict_count": validation["conflict_count"],
        "constraint_violations": validation["constraint_violations"],
        "violations": validation["violations"],
        "is_feasible": validation["is_feasible"],
        "feasibility_status": validation["feasibility_status"],
        "assigned_teams": validation["assigned_teams"],
        "scheduled_count": validation["scheduled_count"],
        "unscheduled_road_ids": validation["unscheduled_road_ids"],
    }


def generate_explanation(
    road: Dict,
    slot: Dict,
    assigned_team: Dict,
    all_assignments: Dict[int, int],
    roads_by_id: Dict[int, Dict],
    conflict_pairs: set,
    slots: List[Dict],
) -> str:
    """
    Generate a transparent, non-technical explanation grounded strictly in actual
    input data and optimization output.
    """
    reasons = []

    priority = road.get("priority", "Medium")
    condition = road.get("road_condition", "Moderate")
    traffic = road.get("traffic_level", "Medium")
    is_emergency = bool(road.get("emergency_route"))

    if priority == "Emergency" or condition == "Critical":
        reasons.append(
            f"Prioritized in slot #{slot['slot_index'] + 1} ({slot['date']}) because its priority is "
            f"{priority} and road condition is {condition}."
        )
    else:
        reasons.append(
            f"Scheduled on {slot['date']} during {slot['label']} based on {priority} priority and {condition} condition."
        )

    if slot.get("is_off_peak") and traffic in ("High", "Medium"):
        reasons.append(
            f"Assigned to an off-peak window ({slot['start_time']}-{slot['end_time']}) to reduce "
            f"disruption for {traffic.lower()}-traffic flow."
        )
    elif slot.get("duration_hours", 4) >= road.get("repair_duration", 4):
        reasons.append(
            f"Fits the {road['repair_duration']}-hour repair duration within the {slot['duration_hours']}-hour slot."
        )

    if is_emergency:
        reasons.append(
            "Protected as an Emergency Route so no other emergency corridor is closed in the same time slot."
        )

    # Check if delayed due to a conflicting road in an earlier slot
    r_id = road["road_id"]
    for pair in conflict_pairs:
        if r_id in pair:
            other_id = pair[1] if pair[0] == r_id else pair[0]
            other_slot_idx = all_assignments.get(other_id)
            if other_slot_idx is not None and other_slot_idx != slot["slot_index"]:
                other_name = roads_by_id.get(other_id, {}).get("road_name", f"Road #{other_id}")
                other_slot = next((s for s in slots if s["slot_index"] == other_slot_idx), None)
                if other_slot and other_slot["time_order"] <= slot["time_order"]:
                    reasons.append(
                        f"Separated from conflicting closure on {other_name} (scheduled in {other_slot['date']} {other_slot['label']})."
                    )
                    break

    if assigned_team:
        reasons.append(
            f"Assigned to {assigned_team['team_name']} ({assigned_team.get('specialization', 'Maintenance')}) "
            f"who is available without overlap in this slot."
        )
    else:
        reasons.append("No idle team was available in this slot; manual team reallocation is required.")

    return " ".join(reasons)
