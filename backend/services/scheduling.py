"""
Scheduling orchestration service connecting database models with Classical
and Quantum QAOA optimization engines, including What-If Simulation.
"""

import json
from typing import Dict, List, Optional

from database.db import db
from database.models import Constraint, MaintenanceTeam, OptimizationRun, Road, Traffic
from quantum.classical_solver import solve_classical
from quantum.constraints import generate_time_slots
from quantum.qaoa_solver import solve_qaoa
from services.analytics import get_settings_dict


def _prepare_road_dicts(
    road_ids: Optional[List[int]] = None,
    max_roads: Optional[int] = None,
    include_scheduled: bool = False,
) -> List[Dict]:
    """Load road dicts enriched with Traffic disruption data."""
    query = Road.query
    if road_ids:
        query = query.filter(Road.road_id.in_(road_ids))
    else:
        allowed_statuses = ["Pending", "Scheduled"] if include_scheduled else ["Pending"]
        query = query.filter(Road.maintenance_status.in_(allowed_statuses))

    roads = query.order_by(Road.road_id.asc()).all()
    if not roads and not road_ids:
        # Fallback to any non-completed roads if no Pending roads remain
        roads = Road.query.filter(Road.maintenance_status != "Completed").order_by(Road.road_id.asc()).all()

    priority_rank = {"Emergency": 0, "High": 1, "Medium": 2, "Low": 3}
    condition_rank = {"Critical": 0, "Poor": 1, "Moderate": 2, "Good": 3}
    roads.sort(
        key=lambda r: (
            priority_rank.get(r.priority, 9),
            condition_rank.get(r.road_condition, 9),
            r.road_id,
        )
    )

    if max_roads and len(roads) > max_roads:
        roads = roads[:max_roads]

    traffic_by_road = {t.road_id: t for t in Traffic.query.all()}
    result = []
    for r in roads:
        d = r.to_dict()
        t = traffic_by_road.get(r.road_id)
        d["estimated_disruption"] = t.estimated_disruption if t else None
        result.append(d)
    return result


def _prepare_teams(team_ids: Optional[List[int]] = None) -> List[Dict]:
    if team_ids:
        teams = MaintenanceTeam.query.filter(MaintenanceTeam.team_id.in_(team_ids)).all()
    else:
        teams = MaintenanceTeam.query.filter_by(availability_status="Available").all()
    return [t.to_dict() for t in teams]


def _save_optimization_run(result: Dict, metadata: Dict) -> OptimizationRun:
    run = OptimizationRun(
        algorithm=result["algorithm"],
        objective_score=result["objective_score"],
        execution_time=result["execution_time"],
        total_cost=result["total_cost"],
        total_disruption=result["total_disruption"],
        priority_penalty=result["priority_penalty"],
        conflict_penalty=result["conflict_penalty"],
        conflict_count=result["conflict_count"],
        constraint_violations=result["constraint_violations"],
        feasibility_status=result["feasibility_status"],
        details_json=json.dumps(
            {
                "metadata": metadata,
                "schedules": result.get("schedules", []),
                "deferred_roads": result.get("deferred_roads", []),
                "violations": result.get("violations", []),
                "notes": result.get("notes", ""),
                "qaoa_info": result.get("qaoa_info"),
            }
        ),
    )
    db.session.add(run)
    db.session.commit()
    return run


def run_optimization(
    method: str,
    params: Dict,
    save_run: bool = True,
) -> Dict:
    """Run Classical or Quantum QAOA optimization and persist OptimizationRun."""
    settings = get_settings_dict()

    road_ids = params.get("road_ids")
    team_ids = params.get("team_ids")
    start_date = params.get("start_date") or "2026-12-07"
    end_date = params.get("end_date") or "2026-12-10"
    num_slots = int(params.get("num_slots", 4))
    budget = float(params.get("budget", settings["default_budget"]))
    reps = int(params.get("qaoa_reps", settings["qaoa_reps"]))
    max_qaoa_roads = int(params.get("max_qaoa_roads", settings["max_qaoa_roads"]))

    weights = {
        "w1_traffic": float(params.get("w1_traffic", settings["w1_traffic"])),
        "w2_cost": float(params.get("w2_cost", settings["w2_cost"])),
        "w3_priority": float(params.get("w3_priority", settings["w3_priority"])),
        "w4_conflict": float(params.get("w4_conflict", settings["w4_conflict"])),
    }

    is_quantum = method.lower() in ("quantum", "qaoa", "quantum qaoa")
    cap = max_qaoa_roads if is_quantum else params.get("max_roads")
    roads = _prepare_road_dicts(
        road_ids=road_ids,
        max_roads=cap,
        include_scheduled=bool(params.get("include_scheduled", False)),
    )
    available_teams = _prepare_teams(team_ids=team_ids)
    constraints_list = [c.to_dict() for c in Constraint.query.all()]
    slots = generate_time_slots(start_date, end_date, num_slots=num_slots)

    if is_quantum:
        result = solve_qaoa(
            roads=roads,
            slots=slots,
            available_teams=available_teams,
            constraints_list=constraints_list,
            budget=budget,
            weights=weights,
            reps=reps,
        )
    else:
        result = solve_classical(
            roads=roads,
            slots=slots,
            available_teams=available_teams,
            constraints_list=constraints_list,
            budget=budget,
            weights=weights,
        )

    metadata = {
        "start_date": start_date,
        "end_date": end_date,
        "num_slots": len(slots),
        "budget": budget,
        "weights": weights,
        "road_count": len(roads),
        "team_count": len(available_teams),
    }

    if save_run:
        run = _save_optimization_run(result, metadata)
        result["run_id"] = run.run_id

    result["input_summary"] = metadata
    result["slots"] = slots
    return result


def run_comparison(params: Dict) -> Dict:
    """
    Run BOTH Classical and Quantum QAOA on the IDENTICAL subset of roads,
    slots, teams, constraints, budget, and weights.
    """
    settings = get_settings_dict()
    max_qaoa_roads = int(params.get("max_qaoa_roads", settings["max_qaoa_roads"]))
    road_ids = params.get("road_ids")
    roads = _prepare_road_dicts(
        road_ids=road_ids,
        max_roads=max_qaoa_roads,
        include_scheduled=bool(params.get("include_scheduled", False)),
    )
    identical_road_ids = [r["road_id"] for r in roads]

    shared_params = dict(params)
    shared_params["road_ids"] = identical_road_ids
    shared_params["max_qaoa_roads"] = len(identical_road_ids) or max_qaoa_roads

    classical_res = run_optimization("classical", shared_params, save_run=True)
    quantum_res = run_optimization("quantum", shared_params, save_run=True)

    c_score = classical_res["objective_score"]
    q_score = quantum_res["objective_score"]
    if abs(c_score - q_score) < 1e-4:
        lower_score_method = "Tie (Equal Objective Score)"
    elif q_score < c_score:
        lower_score_method = "Quantum QAOA"
    else:
        lower_score_method = "Classical (Branch & Bound)"

    return {
        "identical_road_ids": identical_road_ids,
        "roads_compared": roads,
        "classical": classical_res,
        "quantum": quantum_res,
        "lower_score_method": lower_score_method,
        "scientific_note": (
            "QAOA is executed on a local classical quantum simulator (Qiskit) for small problem "
            "instances to demonstrate quantum combinatorial optimization workflows. Simulator timing "
            "reflects classical statevector/circuit simulation overhead and does not establish "
            "quantum advantage over classical solvers."
        ),
    }


def run_what_if_simulation(params: Dict) -> Dict:
    """
    Run a baseline optimization vs a What-If scenario with temporary overrides
    (traffic levels, priorities, budget, available team count, number of slots)
    without modifying persisted database records.
    """
    settings = get_settings_dict()
    max_roads = int(params.get("max_roads", settings["max_qaoa_roads"]))
    road_ids = params.get("road_ids")

    base_roads = _prepare_road_dicts(road_ids=road_ids, max_roads=max_roads, include_scheduled=True)
    base_teams = _prepare_teams()
    constraints_list = [c.to_dict() for c in Constraint.query.all()]

    start_date = params.get("start_date") or "2026-12-07"
    end_date = params.get("end_date") or "2026-12-10"
    base_slots_count = int(params.get("base_num_slots", 4))
    base_budget = float(params.get("base_budget", settings["default_budget"]))
    weights = {
        "w1_traffic": float(params.get("w1_traffic", settings["w1_traffic"])),
        "w2_cost": float(params.get("w2_cost", settings["w2_cost"])),
        "w3_priority": float(params.get("w3_priority", settings["w3_priority"])),
        "w4_conflict": float(params.get("w4_conflict", settings["w4_conflict"])),
    }

    method = (params.get("method") or "classical").lower()
    solver = solve_qaoa if method in ("quantum", "qaoa") else solve_classical

    base_slots = generate_time_slots(start_date, end_date, num_slots=base_slots_count)
    previous_result = solver(
        roads=base_roads,
        slots=base_slots,
        available_teams=base_teams,
        constraints_list=constraints_list,
        budget=base_budget,
        weights=weights,
    )

    # Apply What-If overrides in memory
    sim_roads = [dict(r) for r in base_roads]
    overrides = params.get("road_overrides") or {}
    traffic_disruption_map = {"Low": 25.0, "Medium": 55.0, "High": 88.0}
    for r in sim_roads:
        ov = overrides.get(str(r["road_id"])) or overrides.get(r["road_id"])
        if ov:
            if ov.get("traffic_level") in traffic_disruption_map:
                r["traffic_level"] = ov["traffic_level"]
                r["estimated_disruption"] = traffic_disruption_map[ov["traffic_level"]]
            if ov.get("priority") in ("Low", "Medium", "High", "Emergency"):
                r["priority"] = ov["priority"]

    new_budget = float(params.get("new_budget", base_budget))
    new_slots_count = int(params.get("new_num_slots", base_slots_count))
    new_team_count = int(params.get("new_team_count", len(base_teams)))
    new_team_count = max(1, min(new_team_count, max(1, len(base_teams))))
    sim_teams = base_teams[:new_team_count]
    new_slots = generate_time_slots(start_date, end_date, num_slots=new_slots_count)

    new_result = solver(
        roads=sim_roads,
        slots=new_slots,
        available_teams=sim_teams,
        constraints_list=constraints_list,
        budget=new_budget,
        weights=weights,
    )

    return {
        "previous_schedule": previous_result,
        "new_schedule": new_result,
        "deltas": {
            "objective_score_change": round(
                new_result["objective_score"] - previous_result["objective_score"], 2
            ),
            "disruption_change": round(
                new_result["total_disruption"] - previous_result["total_disruption"], 2
            ),
            "cost_change": round(
                new_result["total_cost"] - previous_result["total_cost"], 2
            ),
        },
        "scenario": {
            "base_budget": base_budget,
            "new_budget": new_budget,
            "base_num_slots": base_slots_count,
            "new_num_slots": new_slots_count,
            "base_team_count": len(base_teams),
            "new_team_count": len(sim_teams),
            "method": new_result["algorithm"],
        },
    }
