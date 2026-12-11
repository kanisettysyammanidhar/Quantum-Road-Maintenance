"""
Constraint definition and validation module for Road Maintenance Scheduling.

Supports all 8 scheduling constraints:
1. High-priority and critical roads prioritized for earlier slots (via objective/delay penalty)
2. Heavy-traffic roads preferred during off-peak periods
3. Conflicting road closures cannot be scheduled in the same time slot
4. A maintenance team cannot handle multiple jobs in the same time slot
5. Total repair cost must stay within available budget
6. Emergency routes cannot be disrupted simultaneously in the same slot
7. Repair duration must fit within the selected time slot duration
8. Each scheduled job receives a valid date, time slot, and team
"""

from datetime import datetime, timedelta
from typing import Dict, List, Tuple


SLOT_TEMPLATES = [
    {
        "label": "Night Off-Peak (22:00-04:00)",
        "start_time": "22:00",
        "end_time": "04:00",
        "duration_hours": 6,
        "traffic_factor": 0.35,
        "is_off_peak": True,
    },
    {
        "label": "Mid-Day (12:00-16:00)",
        "start_time": "12:00",
        "end_time": "16:00",
        "duration_hours": 4,
        "traffic_factor": 0.65,
        "is_off_peak": False,
    },
    {
        "label": "Peak Morning (08:00-12:00)",
        "start_time": "08:00",
        "end_time": "12:00",
        "duration_hours": 4,
        "traffic_factor": 1.00,
        "is_off_peak": False,
    },
    {
        "label": "Peak Evening (16:00-20:00)",
        "start_time": "16:00",
        "end_time": "20:00",
        "duration_hours": 4,
        "traffic_factor": 0.95,
        "is_off_peak": False,
    },
]


def generate_time_slots(
    start_date_str: str,
    end_date_str: str,
    num_slots: int = 4,
) -> List[Dict]:
    """Generate ordered maintenance time slots across the requested date range."""
    try:
        start_dt = datetime.strptime(start_date_str, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        start_dt = datetime.utcnow().date() + timedelta(days=1)

    try:
        end_dt = datetime.strptime(end_date_str, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        end_dt = start_dt + timedelta(days=3)

    if end_dt < start_dt:
        end_dt = start_dt + timedelta(days=2)

    total_days = max(1, (end_dt - start_dt).days + 1)
    num_slots = max(2, min(int(num_slots), 8))

    # Build a balanced sequence of Night Off-Peak, Mid-Day, and Peak slots across days
    slots = []
    # Pattern prioritizes Night Off-Peak and Mid-Day across consecutive days
    pattern = [0, 1, 0, 2, 0, 3, 1, 0]
    for idx in range(num_slots):
        day_offset = (idx // 2) % total_days
        slot_date = (start_dt + timedelta(days=day_offset)).strftime("%Y-%m-%d")
        template = SLOT_TEMPLATES[pattern[idx % len(pattern)]]
        slots.append(
            {
                "slot_index": idx,
                "date": slot_date,
                "label": template["label"],
                "start_time": template["start_time"],
                "end_time": template["end_time"],
                "duration_hours": template["duration_hours"],
                "traffic_factor": template["traffic_factor"],
                "is_off_peak": template["is_off_peak"],
                "time_order": idx,
            }
        )
    return slots


def build_conflict_pairs(constraints_list: List[Dict]) -> set:
    """Extract normalized pairs (min_id, max_id) of conflicting road IDs."""
    pairs = set()
    for c in constraints_list:
        if c.get("constraint_type") == "conflict_road":
            try:
                r1 = int(c["road_id"])
                r2 = int(c["constraint_value"])
                if r1 != r2:
                    pairs.add((min(r1, r2), max(r1, r2)))
            except (ValueError, TypeError, KeyError):
                continue
    return pairs


def assign_teams_for_schedule(
    assignments: Dict[int, int],
    roads_by_id: Dict[int, Dict],
    available_teams: List[Dict],
) -> Tuple[Dict[int, Dict], int]:
    """
    Assign an available maintenance team to each scheduled road without double-booking
    a team in the same time slot.

    Returns:
        (road_id -> team dict or None, team_conflict_count)
    """
    slot_to_roads: Dict[int, List[int]] = {}
    for road_id, slot_idx in assignments.items():
        if slot_idx is not None and slot_idx >= 0:
            slot_to_roads.setdefault(slot_idx, []).append(road_id)

    assigned_team_map: Dict[int, Dict] = {}
    team_conflicts = 0

    for slot_idx, road_ids in slot_to_roads.items():
        free_teams = list(available_teams)
        used_team_ids = set()

        # First pass: honor preferred_team when available and unused in this slot
        remaining_roads = []
        for r_id in sorted(road_ids):
            pref_name = (roads_by_id[r_id].get("preferred_team") or "").strip()
            matched = next(
                (t for t in free_teams if t["team_name"] == pref_name and t["team_id"] not in used_team_ids),
                None,
            )
            if matched:
                assigned_team_map[r_id] = matched
                used_team_ids.add(matched["team_id"])
            else:
                remaining_roads.append(r_id)

        # Second pass: assign remaining free teams in this slot
        for r_id in remaining_roads:
            next_team = next((t for t in free_teams if t["team_id"] not in used_team_ids), None)
            if next_team:
                assigned_team_map[r_id] = next_team
                used_team_ids.add(next_team["team_id"])
            else:
                assigned_team_map[r_id] = None
                team_conflicts += 1

    return assigned_team_map, team_conflicts


def validate_schedule(
    assignments: Dict[int, int],
    roads: List[Dict],
    slots: List[Dict],
    available_teams: List[Dict],
    conflict_pairs: set,
    budget: float,
    require_all_scheduled: bool = True,
) -> Dict:
    """
    Validate a schedule assignment against all hard constraints.

    Returns detailed validation metrics, conflict count, violation messages, and team assignments.
    """
    roads_by_id = {r["road_id"]: r for r in roads}
    slots_by_idx = {s["slot_index"]: s for s in slots}

    violations = []
    conflict_count = 0

    scheduled_roads = [r_id for r_id, s_idx in assignments.items() if s_idx is not None and s_idx >= 0]
    unscheduled_roads = [r["road_id"] for r in roads if r["road_id"] not in scheduled_roads]

    # Check Constraint 8: All jobs scheduled (when budget permits or required)
    if require_all_scheduled and unscheduled_roads:
        names = [roads_by_id[r_id]["road_name"] for r_id in unscheduled_roads if r_id in roads_by_id]
        violations.append(f"Unscheduled roads: {', '.join(names)}")

    # Check Constraint 5: Budget limit
    total_cost = sum(roads_by_id[r_id]["repair_cost"] for r_id in scheduled_roads if r_id in roads_by_id)
    if total_cost > budget + 1e-6:
        violations.append(
            f"Total repair cost ({total_cost:,.0f}) exceeds available budget ({budget:,.0f})."
        )

    # Check Constraint 7: Duration fits slot
    for r_id in scheduled_roads:
        s_idx = assignments[r_id]
        slot = slots_by_idx.get(s_idx)
        road = roads_by_id.get(r_id)
        if not slot or not road:
            violations.append(f"Invalid slot {s_idx} for road ID {r_id}.")
            continue
        if road["repair_duration"] > slot["duration_hours"]:
            violations.append(
                f"{road['road_name']} requires {road['repair_duration']}h, exceeding "
                f"{slot['label']} ({slot['duration_hours']}h)."
            )

    # Group by slot for simultaneous checks
    slot_groups: Dict[int, List[int]] = {}
    for r_id in scheduled_roads:
        slot_groups.setdefault(assignments[r_id], []).append(r_id)

    for s_idx, r_ids in slot_groups.items():
        slot_label = slots_by_idx[s_idx]["label"] if s_idx in slots_by_idx else f"Slot {s_idx}"

        # Constraint 3: Conflicting road closures in same slot
        for i in range(len(r_ids)):
            for j in range(i + 1, len(r_ids)):
                pair = (min(r_ids[i], r_ids[j]), max(r_ids[i], r_ids[j]))
                if pair in conflict_pairs:
                    conflict_count += 1
                    violations.append(
                        f"Conflicting road closure in {slot_label} on {slots_by_idx[s_idx]['date']}: "
                        f"{roads_by_id[pair[0]]['road_name']} & {roads_by_id[pair[1]]['road_name']}."
                    )

        # Constraint 6: Emergency routes protected from simultaneous disruption
        emerg_roads = [r_id for r_id in r_ids if roads_by_id[r_id].get("emergency_route")]
        if len(emerg_roads) > 1:
            conflict_count += len(emerg_roads) - 1
            names = [roads_by_id[r_id]["road_name"] for r_id in emerg_roads]
            violations.append(
                f"Multiple emergency routes scheduled simultaneously in {slot_label}: {', '.join(names)}."
            )

    # Constraint 4: Team availability in same slot
    assigned_teams, team_conflicts = assign_teams_for_schedule(assignments, roads_by_id, available_teams)
    if team_conflicts > 0:
        conflict_count += team_conflicts
        violations.append(
            f"Team capacity exceeded: {team_conflicts} job(s) lack an available maintenance team."
        )

    is_feasible = len(violations) == 0
    return {
        "is_feasible": is_feasible,
        "feasibility_status": "Feasible" if is_feasible else "Infeasible",
        "constraint_violations": len(violations),
        "conflict_count": conflict_count,
        "violations": violations,
        "assigned_teams": assigned_teams,
        "total_cost": round(total_cost, 2),
        "scheduled_count": len(scheduled_roads),
        "unscheduled_road_ids": unscheduled_roads,
    }
