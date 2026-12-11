let cmpMetricsChartInst = null;
let cmpTimeChartInst = null;

document.addEventListener("DOMContentLoaded", async () => {
  const user = await ensureAuthenticated(
    "Classical vs Quantum Comparison",
    "Identical-Input Benchmarking of Branch-and-Bound vs Qiskit QAOA"
  );
  if (!user) return;

  try {
    const sRes = await apiFetch("/api/settings");
    document.getElementById("cmpBudget").value = sRes.settings.default_budget;
  } catch {
    // Use default
  }

  document.getElementById("compareForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = document.getElementById("runCompareBtn");
    const orig = btn.innerHTML;
    btn.disabled = true;
    btn.textContent = "Running Both Classical & QAOA Solvers...";

    try {
      const res = await apiFetch("/api/optimize/compare", {
        method: "POST",
        body: JSON.stringify({
          budget: Number(document.getElementById("cmpBudget").value),
          num_slots: Number(document.getElementById("cmpSlots").value),
          qaoa_reps: Number(document.getElementById("cmpReps").value),
          max_qaoa_roads: Number(document.getElementById("cmpRoadLimit").value),
        }),
      });
      renderComparison(res);
      showToast("Comparison run completed!", "success");
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      btn.disabled = false;
      btn.innerHTML = orig;
      if (window.lucide) window.lucide.createIcons();
    }
  });
});

function renderComparison(res) {
  const c = res.classical;
  const q = res.quantum;
  document.getElementById("compareResultSection").classList.remove("d-none");

  document.getElementById("compareCards").innerHTML = `
    <div class="kpi-card"><div><div class="kpi-label">Lower Objective Score</div><div class="kpi-value" style="font-size:17px;">${escapeHtml(res.lower_score_method)}</div></div><div class="kpi-icon kpi-green"><i data-lucide="award"></i></div></div>
    <div class="kpi-card"><div><div class="kpi-label">Classical Score</div><div class="kpi-value">${c.objective_score}</div></div><div class="kpi-icon kpi-blue"><i data-lucide="sliders"></i></div></div>
    <div class="kpi-card"><div><div class="kpi-label">Quantum QAOA Score</div><div class="kpi-value">${q.objective_score}</div></div><div class="kpi-icon kpi-teal"><i data-lucide="cpu"></i></div></div>
    <div class="kpi-card"><div><div class="kpi-label">Roads Benchmarked</div><div class="kpi-value">${res.roads_compared.length}</div></div><div class="kpi-icon kpi-blue"><i data-lucide="map"></i></div></div>
  `;

  document.getElementById("compareScientificNote").innerHTML = `
    <i data-lucide="alert-triangle" style="width:18px;height:18px;flex-shrink:0;"></i>
    <div><strong>Result Interpretation:</strong> ${escapeHtml(res.scientific_note)}</div>
  `;

  const metricsRows = [
    ["Objective Score", c.objective_score, q.objective_score],
    ["Total Traffic Disruption", c.total_disruption, q.total_disruption],
    ["Total Maintenance Cost", formatCurrency(c.total_cost), formatCurrency(q.total_cost)],
    ["Priority Delay Penalty", c.priority_penalty, q.priority_penalty],
    ["Scheduling Conflicts", c.conflict_count, q.conflict_count],
    ["Constraint Violations", c.constraint_violations, q.constraint_violations],
    ["Execution Time (seconds)", `${c.execution_time}s`, `${q.execution_time}s`],
    ["Final Feasibility", statusBadge(c.feasibility_status), statusBadge(q.feasibility_status)],
  ];

  document.getElementById("cmpMetricsTable").innerHTML = metricsRows.map(
    ([label, cv, qv]) => `<tr><td><strong>${label}</strong></td><td>${cv}</td><td>${qv}</td></tr>`
  ).join("");

  const renderSchedRows = (list) => list.length
    ? list.map((s) => `
      <tr>
        <td><strong>${escapeHtml(s.road_name)}</strong></td>
        <td>${escapeHtml(s.maintenance_date)}<div class="text-muted" style="font-size:11px;">${escapeHtml(s.start_time)}-${escapeHtml(s.end_time)}</div></td>
        <td>${escapeHtml(s.assigned_team)}</td>
        <td>${Number(s.expected_disruption).toFixed(1)}</td>
      </tr>`).join("")
    : `<tr><td colspan="4" class="text-muted">No schedule items.</td></tr>`;

  document.getElementById("cmpClassicalSched").innerHTML = renderSchedRows(c.schedules);
  document.getElementById("cmpQuantumSched").innerHTML = renderSchedRows(q.schedules);

  if (cmpMetricsChartInst) cmpMetricsChartInst.destroy();
  cmpMetricsChartInst = new Chart(document.getElementById("cmpMetricsChart"), {
    type: "bar",
    data: {
      labels: ["Objective Score", "Traffic Disruption", "Priority Penalty", "Conflicts"],
      datasets: [
        { label: "Classical", data: [c.objective_score, c.total_disruption, c.priority_penalty, c.conflict_count], backgroundColor: "#2563EB", borderRadius: 5 },
        { label: "Quantum QAOA", data: [q.objective_score, q.total_disruption, q.priority_penalty, q.conflict_count], backgroundColor: "#0D9488", borderRadius: 5 },
      ],
    },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: "bottom" } } },
  });

  if (cmpTimeChartInst) cmpTimeChartInst.destroy();
  cmpTimeChartInst = new Chart(document.getElementById("cmpTimeChart"), {
    type: "bar",
    data: {
      labels: ["Classical Solver", "Quantum QAOA (Aer Simulator)"],
      datasets: [{
        label: "Execution Time (s)",
        data: [c.execution_time, q.execution_time],
        backgroundColor: ["#2563EB", "#0D9488"],
        borderRadius: 6,
      }],
    },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } } },
  });

  if (window.lucide) window.lucide.createIcons();
}
