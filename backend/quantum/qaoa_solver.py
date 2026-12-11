"""
Quantum Optimization Engine using Qiskit QAOA (Quantum Approximate Optimization Algorithm).

Workflow:
1. Formulate road-to-slot scheduling as a QuadraticProgram (binary variables x_{r,s}).
2. Encode the identical objective terms (traffic disruption, maintenance cost, priority delay)
   and constraint penalties (one-slot assignment, duration fit, road conflicts, emergency route
   protection, team capacity, and budget limit) into a QUBO without slack-qubit explosion.
3. Execute QAOA with COBYLA optimizer on the Qiskit Aer simulator (SamplerV2).
4. Inspect measured quantum bitstring samples, decode to schedules, and validate hard constraints.
5. If finite-shot QAOA sampling does not directly produce a feasible bitstring, apply a
   documented greedy constraint-repair fallback and transparently report it.
"""

import time
from typing import Dict, List, Optional, Tuple

from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_aer import AerSimulator
from qiskit_aer.primitives import SamplerV2 as AerSamplerV2
from qiskit_algorithms import QAOA
from qiskit_algorithms.optimizers import COBYLA
from qiskit_optimization import QuadraticProgram
from qiskit_optimization.algorithms import MinimumEigenOptimizer
from qiskit_optimization.converters import QuadraticProgramToQubo

from quantum.constraints import build_conflict_pairs
from quantum.objective_function import (
    CONDITION_WEIGHT,
    PRIORITY_WEIGHT,
    compute_priority_delay,
    compute_road_slot_disruption,
    evaluate_schedule,
    generate_explanation,
)


def _var_name(r_idx: int, s_idx: int) -> str:
    return f"x_{r_idx}_{s_idx}"


def _decode_bitstring_vector(
    vec,
    roads: List[Dict],
    slots: List[Dict],
    var_index_map: Dict[Tuple[int, int], int],
) -> Dict[int, int]:
    """Decode a binary vector into a {road_id: slot_index} mapping (choosing lowest-cost slot if >1 active)."""
    assignments: Dict[int, int] = {}
    for r_i, road in enumerate(roads):
        active_slots = []
        for s_i, slot in enumerate(slots):
            idx = var_index_map[(r_i, s_i)]
            if round(float(vec[idx])) == 1:
                active_slots.append(slot)
        if active_slots:
            # If QUBO sample activated >1 slot for a road, pick the earliest valid-duration slot
            valid = [s for s in active_slots if road["repair_duration"] <= s["duration_hours"]]
            chosen = valid[0] if valid else active_slots[0]
            assignments[road["road_id"]] = chosen["slot_index"]
    return assignments


def _repair_qaoa_assignment(
    seed_assignments: Dict[int, int],
    roads: List[Dict],
    slots: List[Dict],
    available_teams: List[Dict],
    conflict_pairs: set,
    budget: float,
    weights: Dict[str, float],
) -> Dict[int, int]:
    """
    Documented fallback: starting from QAOA's best sampled bitstring, repair constraint
    violations greedily in priority order while staying within budget and slot limits.
    """
    ordered_roads = sorted(
        roads,
        key=lambda r: (
            PRIORITY_WEIGHT.get(r.get("priority", "Medium"), 12.0)
            + CONDITION_WEIGHT.get(r.get("road_condition", "Moderate"), 4.0)
        ),
        reverse=True,
    )
    roads_by_id = {r["road_id"]: r for r in roads}
    slots_by_idx = {s["slot_index"]: s for s in slots}
    num_teams = len(available_teams)

    repaired: Dict[int, int] = {}
    slot_occ: Dict[int, List[int]] = {s["slot_index"]: [] for s in slots}
    running_cost = 0.0

    def compatible(road: Dict, s_idx: int) -> bool:
        slot = slots_by_idx[s_idx]
        if road["repair_duration"] > slot["duration_hours"]:
            return False
        occ = slot_occ[s_idx]
        if num_teams <= 0 or len(occ) >= num_teams:
            return False
        r_id = road["road_id"]
        for other_id in occ:
            if (min(r_id, other_id), max(r_id, other_id)) in conflict_pairs:
                return False
            if road.get("emergency_route") and roads_by_id[other_id].get("emergency_route"):
                return False
        return True

    w1 = float(weights.get("w1_traffic", 1.0))
    w2 = float(weights.get("w2_cost", 0.5))
    w3 = float(weights.get("w3_priority", 1.5))

    for road in ordered_roads:
        r_id = road["road_id"]
        r_cost = float(road["repair_cost"])
        if running_cost + r_cost > budget + 1e-6:
            continue

        # Prefer QAOA's proposed slot if compatible
        proposed_slot = seed_assignments.get(r_id)
        if proposed_slot in slots_by_idx and compatible(road, proposed_slot):
            repaired[r_id] = proposed_slot
            slot_occ[proposed_slot].append(r_id)
            running_cost += r_cost
            continue

        # Otherwise choose lowest-objective compatible slot
        candidates = [s for s in slots if compatible(road, s["slot_index"])]
        if candidates:
            best_s = min(
                candidates,
                key=lambda s: (
                    w1 * compute_road_slot_disruption(road, s)
                    + w2 * (r_cost / 1000.0)
                    + w3 * compute_priority_delay(road, s)
                ),
            )
            repaired[r_id] = best_s["slot_index"]
            slot_occ[best_s["slot_index"]].append(r_id)
            running_cost += r_cost

    return repaired


def solve_qaoa(
    roads: List[Dict],
    slots: List[Dict],
    available_teams: List[Dict],
    constraints_list: List[Dict],
    budget: float,
    weights: Dict[str, float],
    reps: int = 1,
    max_iter: int = 40,
    shots: int = 1024,
) -> Dict:
    """
    Solve road maintenance scheduling via Qiskit QAOA on Aer Simulator.
    """
    start_ts = time.perf_counter()

    if not roads:
        return {
            "algorithm": "Quantum QAOA (Qiskit Aer)",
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
            "qaoa_info": {"qubits": 0, "reps": reps, "shots": shots},
            "notes": "No roads selected for scheduling.",
        }

    # Cap slots to keep qubit count <= 16 for responsive Aer simulation
    effective_slots = slots[:4] if len(roads) * len(slots) > 16 else slots
    if len(roads) * len(effective_slots) > 16:
        max_r = max(1, 16 // len(effective_slots))
        roads = roads[:max_r]

    conflict_pairs = build_conflict_pairs(constraints_list)
    roads_by_id = {r["road_id"]: r for r in roads}
    slots_by_idx = {s["slot_index"]: s for s in effective_slots}
    num_teams = max(1, len(available_teams))

    total_required_cost = sum(float(r["repair_cost"]) for r in roads)
    all_fit_budget = total_required_cost <= budget + 1e-6

    w1 = float(weights.get("w1_traffic", 1.0))
    w2 = float(weights.get("w2_cost", 0.5))
    w3 = float(weights.get("w3_priority", 1.5))
    w4 = float(weights.get("w4_conflict", 2.5))

    # Build QuadraticProgram with binary variables x_{r_i, s_i}
    qp = QuadraticProgram(name="road_maintenance_qaoa")
    var_index_map: Dict[Tuple[int, int], int] = {}
    var_names = []
    for r_i in range(len(roads)):
        for s_i in range(len(effective_slots)):
            name = _var_name(r_i, s_i)
            qp.binary_var(name=name)
            var_index_map[(r_i, s_i)] = len(var_names)
            var_names.append(name)

    linear_terms: Dict[str, float] = {}
    quadratic_terms: Dict[Tuple[str, str], float] = {}

    def add_quad(v1: str, v2: str, coeff: float) -> None:
        if v1 == v2:
            linear_terms[v1] = linear_terms.get(v1, 0.0) + coeff
        else:
            key = (v1, v2) if v1 < v2 else (v2, v1)
            quadratic_terms[key] = quadratic_terms.get(key, 0.0) + coeff

    # Penalty scale calibrated to objective magnitude
    assign_penalty = 350.0
    conflict_pen = 180.0 * w4
    duration_pen = 450.0 * w4

    for r_i, road in enumerate(roads):
        p_w = PRIORITY_WEIGHT.get(road.get("priority", "Medium"), 12.0)
        c_w = CONDITION_WEIGHT.get(road.get("road_condition", "Moderate"), 4.0)
        road_reward = assign_penalty + (p_w + c_w) * 4.0

        for s_i, slot in enumerate(effective_slots):
            v = _var_name(r_i, s_i)
            disruption = compute_road_slot_disruption(road, slot)
            cost_term = float(road["repair_cost"]) / 1000.0
            delay = compute_priority_delay(road, slot)
            base_cost = w1 * disruption + w2 * cost_term + w3 * delay

            if road["repair_duration"] > slot["duration_hours"]:
                base_cost += duration_pen

            # If budget fits all roads, enforce (sum_s x_{r,s} - 1)^2; else reward assignment while penalizing >1 slot
            if all_fit_budget:
                linear_terms[v] = linear_terms.get(v, 0.0) + base_cost - assign_penalty
            else:
                linear_terms[v] = linear_terms.get(v, 0.0) + base_cost - road_reward

        # Prevent assigning the same road to multiple slots: 2 * P * x_{r,s1} * x_{r,s2}
        for s1 in range(len(effective_slots)):
            for s2 in range(s1 + 1, len(effective_slots)):
                add_quad(_var_name(r_i, s1), _var_name(r_i, s2), 2.0 * assign_penalty)

    # Budget excess penalty (if tight budget)
    if not all_fit_budget and budget > 0:
        # Soft quadratic penalty proportional to cost overrun over budget
        budget_scale = 200.0 / max(1.0, (budget / 1000.0) ** 2)
        for r1_i, r1 in enumerate(roads):
            c1 = float(r1["repair_cost"]) / 1000.0
            for s1_i in range(len(effective_slots)):
                v1 = _var_name(r1_i, s1_i)
                add_quad(v1, v1, budget_scale * (c1 * c1 - 2.0 * (budget / 1000.0) * c1))
                for r2_i in range(r1_i + 1, len(roads)):
                    c2 = float(roads[r2_i]["repair_cost"]) / 1000.0
                    for s2_i in range(len(effective_slots)):
                        add_quad(v1, _var_name(r2_i, s2_i), 2.0 * budget_scale * c1 * c2)

    # Per-slot conflicts: road closure conflicts, emergency route overlaps, and team capacity
    for s_i in range(len(effective_slots)):
        for r1_i in range(len(roads)):
            for r2_i in range(r1_i + 1, len(roads)):
                v1 = _var_name(r1_i, s_i)
                v2 = _var_name(r2_i, s_i)
                id1 = roads[r1_i]["road_id"]
                id2 = roads[r2_i]["road_id"]

                pair = (min(id1, id2), max(id1, id2))
                if pair in conflict_pairs:
                    add_quad(v1, v2, conflict_pen)

                if roads[r1_i].get("emergency_route") and roads[r2_i].get("emergency_route"):
                    add_quad(v1, v2, conflict_pen)

                # Encourage spreading jobs across slots based on available team capacity
                team_pen = (conflict_pen * 0.6) if num_teams <= 1 else (conflict_pen * 0.25 / num_teams)
                add_quad(v1, v2, team_pen)

    qp.minimize(linear=linear_terms, quadratic=quadratic_terms)
    qubo = QuadraticProgramToQubo().convert(qp)

    # Execute QAOA on Qiskit Aer Simulator
    num_qubits = qubo.get_num_binary_vars()
    backend_label = "Qiskit AerSimulator (SamplerV2)"
    aer_backend = AerSimulator(method="statevector")
    pass_manager = generate_preset_pass_manager(optimization_level=1, backend=aer_backend)
    sampler = AerSamplerV2(
        default_shots=shots,
        seed=42,
        options={"backend_options": {"method": "statevector"}},
    )

    qaoa = QAOA(
        sampler=sampler,
        optimizer=COBYLA(maxiter=max_iter),
        reps=max(1, int(reps)),
        transpiler=pass_manager,
    )
    optimizer = MinimumEigenOptimizer(qaoa)
    qaoa_result = optimizer.solve(qubo)

    # Evaluate top sampled bitstrings from the quantum measurement distribution
    best_feasible_assignments = None
    best_feasible_eval = None
    best_raw_assignments = _decode_bitstring_vector(qaoa_result.x, roads, effective_slots, var_index_map)
    best_raw_eval = evaluate_schedule(
        assignments=best_raw_assignments,
        roads=roads,
        slots=effective_slots,
        available_teams=available_teams,
        conflict_pairs=conflict_pairs,
        budget=budget,
        weights=weights,
        require_all_scheduled=all_fit_budget,
    )

    sample_count = len(qaoa_result.samples) if hasattr(qaoa_result, "samples") else 0
    for sample in (qaoa_result.samples or [])[:35]:
        cand_assign = _decode_bitstring_vector(sample.x, roads, effective_slots, var_index_map)
        cand_eval = evaluate_schedule(
            assignments=cand_assign,
            roads=roads,
            slots=effective_slots,
            available_teams=available_teams,
            conflict_pairs=conflict_pairs,
            budget=budget,
            weights=weights,
            require_all_scheduled=all_fit_budget,
        )
        if cand_eval["is_feasible"]:
            if best_feasible_eval is None or cand_eval["objective_score"] < best_feasible_eval["objective_score"]:
                best_feasible_eval = cand_eval
                best_feasible_assignments = cand_assign

    fallback_used = False
    raw_quantum_feasible = best_feasible_assignments is not None

    if best_feasible_assignments is not None:
        final_assignments = best_feasible_assignments
        final_eval = best_feasible_eval
        feasibility_label = "Feasible"
        notes = (
            f"QAOA ({num_qubits} qubits, p={reps}, {shots} shots) sampled a strictly feasible "
            f"schedule directly from {sample_count} measured quantum states."
        )
    else:
        # Documented fallback: repair the best sampled QAOA state
        fallback_used = True
        repaired = _repair_qaoa_assignment(
            seed_assignments=best_raw_assignments,
            roads=roads,
            slots=effective_slots,
            available_teams=available_teams,
            conflict_pairs=conflict_pairs,
            budget=budget,
            weights=weights,
        )
        repaired_eval = evaluate_schedule(
            assignments=repaired,
            roads=roads,
            slots=effective_slots,
            available_teams=available_teams,
            conflict_pairs=conflict_pairs,
            budget=budget,
            weights=weights,
            require_all_scheduled=all_fit_budget,
        )
        final_assignments = repaired
        final_eval = repaired_eval
        if repaired_eval["is_feasible"]:
            feasibility_label = "Fallback Used (QAOA + Repair)"
            notes = (
                f"Raw QAOA sampling ({num_qubits} qubits, p={reps}) did not yield a zero-violation bitstring "
                f"(raw violations: {', '.join(best_raw_eval['violations'][:2]) or 'constraint overlap'}). "
                "Applied documented greedy constraint-repair fallback starting from QAOA's best sample."
            )
        else:
            feasibility_label = "Infeasible"
            notes = (
                "Neither QAOA sampling nor constraint-repair fallback could satisfy all constraints "
                "under the current budget/team/slot limits."
            )

    elapsed = round(time.perf_counter() - start_ts, 4)

    scheduled_items = []
    for road in roads:
        r_id = road["road_id"]
        if r_id in final_assignments:
            s_idx = final_assignments[r_id]
            slot = slots_by_idx[s_idx]
            team = final_eval["assigned_teams"].get(r_id)
            disruption = compute_road_slot_disruption(road, slot)
            explanation = generate_explanation(
                road=road,
                slot=slot,
                assigned_team=team,
                all_assignments=final_assignments,
                roads_by_id=roads_by_id,
                conflict_pairs=conflict_pairs,
                slots=effective_slots,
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
                    "optimization_method": "Quantum QAOA",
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
        "algorithm": "Quantum QAOA (Qiskit Aer)",
        "objective_score": final_eval["objective_score"],
        "execution_time": elapsed,
        "total_cost": final_eval["total_cost"],
        "total_disruption": final_eval["total_disruption"],
        "priority_penalty": final_eval["priority_penalty"],
        "conflict_penalty": final_eval["conflict_penalty"],
        "conflict_count": final_eval["conflict_count"],
        "constraint_violations": final_eval["constraint_violations"],
        "violations": final_eval["violations"],
        "feasibility_status": feasibility_label,
        "is_feasible": final_eval["is_feasible"],
        "schedules": scheduled_items,
        "deferred_roads": deferred,
        "qaoa_info": {
            "backend": backend_label,
            "qubits": num_qubits,
            "reps": int(reps),
            "shots": shots,
            "cobyla_maxiter": max_iter,
            "sampled_states_count": sample_count,
            "qubo_fval": round(float(qaoa_result.fval), 3),
            "raw_quantum_feasible": raw_quantum_feasible,
            "fallback_used": fallback_used,
        },
        "notes": notes,
    }
