"""
Classical Optimization Engine for Road Maintenance Scheduling.

Uses exact Branch-and-Bound search (equivalent to exhaustive search with
cost-based pruning for small/medium road sets) on the identical objective
function and constraints used by the Quantum QAOA solver.
"""

import time
from typing import Dict, List, Optional
from quantum.constraints import build_conflict_pairs
from quantum.objective_function import (
    compute_priority_delay,
    compute_road_slot_disruption,
    evaluate_schedule,
    generate_explanation,
    PRIORITY_WEIGHT,
    CONDITION_WEIGHT,
)


def solve_classical(
    roads: List[Dict],
    slots: List[Dict],
    available_teams: List[Dict],
    constraints_list: List[Dict],
    budget: float,
    weights: Dict[str, float],
    time_limit_seconds: float = 3.0,
) -> Dict:
    """
    Find the optimal classical road maintenance schedule using Branch-and-Bound.

    Returns a standardized optimization result dictionary compatible with
    the Quantum QAOA solver output for direct comparison.
    """
    start_ts = time.perf_counter()

    if not roads:
        return {
            "algorithm": "Classical (Branch & Bound)",
            "objective_score": 0.0,
            "execution_time": 0.0,
            "total_cost": 0.0,
            "total_disruption": 0.0,
            "priority_penalty": 0.0,
            "conflict_penalty": 0.0,
            "conflict_count": 0,
            "constraint_violations": 0,
            "violations": [],
            "feasibility_status": "Feasible",
            "is_feasible": True,
            "schedules": [],
            "deferred_roads": [],
            "notes": "No roads selected for scheduling.",
        }

    conflict_pairs = build_conflict_pairs(constraints_list)
    roads_by_id = {r["road_id"]: r for r in roads}
    slots_by_idx = {s["slot_index"]: s for s in slots}
    num_teams = len(available_teams)

    # Sort roads so highest priority / most constrained roads are branched first
    ordered_roads = sorted(
        roads,
        key=lambda r: (
            PRIORITY_WEIGHT.get(r.get("priority", "Medium"), 12.0)
            + CONDITION_WEIGHT.get(r.get("road_condition", "Moderate"), 4.0)
        ),
        reverse=True,
    )

    total_required_cost = sum(float(r["repair_cost"]) for r in ordered_roads)
    all_fit_budget = total_required_cost <= budget + 1e-6

    w1 = float(weights.get("w1_traffic", 1.0))
    w2 = float(weights.get("w2_cost", 0.5))
    w3 = float(weights.get("w3_priority", 1.5))

    # Precompute individual (road, slot) lower-bound costs for fast pruning
    road_slot_cost = {}
    for r in ordered_roads:
        r_id = r["road_id"]
        for s in slots:
            s_idx = s["slot_index"]
            if r["repair_duration"] <= s["duration_hours"]:
                disruption = compute_road_slot_disruption(r, s)
                cost_term = float(r["repair_cost"]) / 1000.0
                delay = compute_priority_delay(r, s)
                road_slot_cost[(r_id, s_idx)] = w1 * disruption + w2 * cost_term + w3 * delay

    best_feasible_score = float("inf")
    best_feasible_assignments: Optional[Dict[int, Optional[int]]] = None

    # Fallback best (even if soft-infeasible) in case no strictly feasible schedule exists
    best_any_score = float("inf")
    best_any_assignments: Optional[Dict[int, Optional[int]]] = None

    slot_occupancy: Dict[int, List[int]] = {s["slot_index"]: [] for s in slots}
    current_assignments: Dict[int, Optional[int]] = {}
    nodes_explored = 0

    def is_slot_compatible(road: Dict, s_idx: int) -> bool:
        """Check hard per-slot compatibility for strict feasible search."""
        slot = slots_by_idx[s_idx]
        if road["repair_duration"] > slot["duration_hours"]:
            return False
        occupants = slot_occupancy[s_idx]
        if num_teams <= 0 or len(occupants) >= num_teams:
            return False
        r_id = road["road_id"]
        for other_id in occupants:
            pair = (min(r_id, other_id), max(r_id, other_id))
            if pair in conflict_pairs:
                return False
            if road.get("emergency_route") and roads_by_id[other_id].get("emergency_route"):
                return False
        return True

    def search(idx: int, running_cost: float, running_obj: float, strict: bool) -> None:
        nonlocal best_feasible_score, best_feasible_assignments
        nonlocal best_any_score, best_any_assignments, nodes_explored

        nodes_explored += 1
        if nodes_explored % 2000 == 0 and (time.perf_counter() - start_ts) > time_limit_seconds:
            return

        if strict and running_obj >= best_feasible_score:
            return
        if not strict and running_obj >= best_any_score:
            return

        if idx == len(ordered_roads):
            eval_res = evaluate_schedule(
                assignments={k: v for k, v in current_assignments.items() if v is not None},
                roads=roads,
                slots=slots,
                available_teams=available_teams,
                conflict_pairs=conflict_pairs,
                budget=budget,
                weights=weights,
                require_all_scheduled=all_fit_budget,
            )
            score = eval_res["objective_score"]
            if eval_res["is_feasible"] and score < best_feasible_score:
                best_feasible_score = score
                best_feasible_assignments = dict(current_assignments)
            if score < best_any_score:
                best_any_score = score
                best_any_assignments = dict(current_assignments)
            return

        road = ordered_roads[idx]
        r_id = road["road_id"]
        r_cost = float(road["repair_cost"])

        # Order candidate slots by lowest individual cost first for quick pruning
        candidate_slots = sorted(
            slots,
            key=lambda s: road_slot_cost.get((r_id, s["slot_index"]), 1e9),
        )

        for s in candidate_slots:
            s_idx = s["slot_index"]
            if strict:
                if running_cost + r_cost > budget + 1e-6:
                    continue
                if not is_slot_compatible(road, s_idx):
                    continue
                step_cost = road_slot_cost[(r_id, s_idx)]
            else:
                if road["repair_duration"] <= s["duration_hours"]:
                    step_cost = road_slot_cost[(r_id, s_idx)]
                else:
                    step_cost = 500.0

            current_assignments[r_id] = s_idx
            slot_occupancy[s_idx].append(r_id)
            search(idx + 1, running_cost + r_cost, running_obj + step_cost, strict)
            slot_occupancy[s_idx].pop()
            del current_assignments[r_id]

        # Option to defer road if budget doesn't fit all roads OR in non-strict pass
        if not all_fit_budget or not strict:
            p_w = PRIORITY_WEIGHT.get(road.get("priority", "Medium"), 12.0)
            c_w = CONDITION_WEIGHT.get(road.get("road_condition", "Moderate"), 4.0)
            defer_penalty = w3 * (p_w + c_w) * (len(slots) + 4)
            current_assignments[r_id] = None
            search(idx + 1, running_cost, running_obj + defer_penalty, strict)
            del current_assignments[r_id]

    # Pass 1: Strict feasible search
    search(0, 0.0, 0.0, strict=True)

    # Pass 2: If strict search found no feasible assignment (e.g. too few slots/teams), find minimum-violation assignment
    if best_feasible_assignments is None:
        search(0, 0.0, 0.0, strict=False)
        chosen = best_any_assignments or {}
    else:
        chosen = best_feasible_assignments

    clean_assignments = {k: v for k, v in chosen.items() if v is not None}
    final_eval = evaluate_schedule(
        assignments=clean_assignments,
        roads=roads,
        slots=slots,
        available_teams=available_teams,
        conflict_pairs=conflict_pairs,
        budget=budget,
        weights=weights,
        require_all_scheduled=all_fit_budget,
    )

    elapsed = round(time.perf_counter() - start_ts, 4)

    scheduled_items = []
    for road in ordered_roads:
        r_id = road["road_id"]
        if r_id in clean_assignments:
            s_idx = clean_assignments[r_id]
            slot = slots_by_idx[s_idx]
            team = final_eval["assigned_teams"].get(r_id)
            disruption = compute_road_slot_disruption(road, slot)
            explanation = generate_explanation(
                road=road,
                slot=slot,
                assigned_team=team,
                all_assignments=clean_assignments,
                roads_by_id=roads_by_id,
                conflict_pairs=conflict_pairs,
                slots=slots,
            )
            scheduled_items.append(
                {
                    "road_id": r_id,
                    "road_name": road["road_name"],
                    "location": road["location"],
                    "priority": road["priority"],
                    "traffic_level": road["traffic_level"],
                    "road_condition": road["road_condition"],
                    "emergency_route": road.get("emergency_route", False),
                    "team_id": team["team_id"] if team else None,
                    "assigned_team": team["team_name"] if team else "Unassigned",
                    "slot_index": s_idx,
                    "maintenance_date": slot["date"],
                    "start_time": slot["start_time"],
                    "end_time": slot["end_time"],
                    "slot_label": slot["label"],
                    "estimated_cost": road["repair_cost"],
                    "expected_disruption": disruption,
                    "optimization_method": "Classical",
                    "objective_score": final_eval["objective_score"],
                    "schedule_status": "Recommended",
                    "explanation": explanation,
                }
            )

    deferred = [
        {
            "road_id": r_id,
            "road_name": roads_by_id[r_id]["road_name"],
            "reason": "Deferred due to budget limit or slot/team capacity constraints."
            if not all_fit_budget
            else "No feasible slot available without violating constraints.",
        }
        for r_id in final_eval["unscheduled_road_ids"]
    ]

    return {
        "algorithm": "Classical (Branch & Bound)",
        "objective_score": final_eval["objective_score"],
        "execution_time": elapsed,
        "total_cost": final_eval["total_cost"],
        "total_disruption": final_eval["total_disruption"],
        "priority_penalty": final_eval["priority_penalty"],
        "conflict_penalty": final_eval["conflict_penalty"],
        "conflict_count": final_eval["conflict_count"],
        "constraint_violations": final_eval["constraint_violations"],
        "violations": final_eval["violations"],
        "feasibility_status": final_eval["feasibility_status"],
        "is_feasible": final_eval["is_feasible"],
        "schedules": scheduled_items,
        "deferred_roads": deferred,
        "nodes_explored": nodes_explored,
        "notes": (
            "Exact classical Branch-and-Bound optimization completed."
            if final_eval["is_feasible"]
            else "No strictly feasible classical schedule exists under current budget/slot/team limits; "
                 "minimum-penalty schedule returned."
        ),
    }
