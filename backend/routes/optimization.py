from flask import Blueprint, jsonify, request
from database.models import OptimizationRun
from routes.auth import login_required
from services.scheduling import run_comparison, run_optimization, run_what_if_simulation

optimization_bp = Blueprint("optimization", __name__)


@optimization_bp.route("/api/optimize/classical", methods=["POST"])
@login_required
def optimize_classical():
    data = request.get_json(silent=True) or {}
    try:
        result = run_optimization("classical", data, save_run=True)
        return jsonify(result), 200
    except Exception as exc:
        return jsonify({"error": f"Classical optimization failed: {str(exc)}"}), 500


@optimization_bp.route("/api/optimize/quantum", methods=["POST"])
@login_required
def optimize_quantum():
    data = request.get_json(silent=True) or {}
    try:
        result = run_optimization("quantum", data, save_run=True)
        return jsonify(result), 200
    except Exception as exc:
        return jsonify({"error": f"Quantum QAOA optimization failed: {str(exc)}"}), 500


@optimization_bp.route("/api/optimize/compare", methods=["POST"])
@login_required
def optimize_compare():
    data = request.get_json(silent=True) or {}
    try:
        result = run_comparison(data)
        return jsonify(result), 200
    except Exception as exc:
        return jsonify({"error": f"Comparison run failed: {str(exc)}"}), 500


@optimization_bp.route("/api/optimize/what-if", methods=["POST"])
@login_required
def optimize_what_if():
    data = request.get_json(silent=True) or {}
    try:
        result = run_what_if_simulation(data)
        return jsonify(result), 200
    except Exception as exc:
        return jsonify({"error": f"What-If simulation failed: {str(exc)}"}), 500


@optimization_bp.route("/api/optimize/results", methods=["GET"])
@login_required
def get_optimization_results():
    limit = min(int(request.args.get("limit", 25)), 100)
    runs = OptimizationRun.query.order_by(OptimizationRun.created_at.desc()).limit(limit).all()
    return jsonify({"results": [r.to_dict() for r in runs]}), 200
