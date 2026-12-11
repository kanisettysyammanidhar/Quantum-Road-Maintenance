document.addEventListener("DOMContentLoaded", async () => {
  const user = await ensureAuthenticated("Authority Dashboard", "Live Infrastructure, Maintenance & Quantum Optimization Overview");
  if (!user) return;

  try {
    const [stats, charts, overview, mapData] = await Promise.all([
      apiFetch("/api/dashboard/stats"),
      apiFetch("/api/dashboard/charts"),
      apiFetch("/api/dashboard/overview"),
      apiFetch("/api/admin/map/complaints"),
    ]);

    document.getElementById("statTotalRoads").textContent = stats.total_roads;
    document.getElementById("statRequiring").textContent = stats.roads_requiring_maintenance;
    document.getElementById("statPending").textContent = stats.pending_maintenance;
    document.getElementById("statCompleted").textContent = stats.completed_maintenance;
    document.getElementById("statHighPriority").textContent = stats.high_priority_roads;
    document.getElementById("statTotalCost").textContent = formatCurrency(stats.total_estimated_cost);

    if (typeof initLiveMap === "function" && document.getElementById("dashboardLiveMap")) {
      const mapCtrl = initLiveMap("dashboardLiveMap", { zoom: 12 });
      if (mapCtrl) mapCtrl.renderAdminLayers(mapData);
    }

    renderCharts(charts);
    renderTables(overview);
  } catch (err) {
    showToast(err.message || "Failed to load dashboard data.", "error");
  }
});

function renderCharts(charts) {
  new Chart(document.getElementById("conditionChart"), {
    type: "doughnut",
    data: {
      labels: charts.condition_distribution.labels,
      datasets: [{
        data: charts.condition_distribution.values,
        backgroundColor: ["#16A34A", "#2563EB", "#F59E0B", "#DC2626"],
      }],
    },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: "bottom" } } },
  });

  new Chart(document.getElementById("trafficChart"), {
    type: "bar",
    data: {
      labels: charts.traffic_distribution.labels,
      datasets: [{
        label: "Roads",
        data: charts.traffic_distribution.values,
        backgroundColor: ["#16A34A", "#F59E0B", "#DC2626"],
        borderRadius: 6,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: { y: { beginAtZero: true, ticks: { stepSize: 1 } } },
    },
  });

  new Chart(document.getElementById("statusChart"), {
    type: "pie",
    data: {
      labels: charts.status_distribution.labels,
      datasets: [{
        data: charts.status_distribution.values,
        backgroundColor: ["#F59E0B", "#2563EB", "#0D9488", "#16A34A"],
      }],
    },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: "bottom" } } },
  });

  new Chart(document.getElementById("priorityChart"), {
    type: "bar",
    data: {
      labels: charts.priority_distribution.labels,
      datasets: [{
        label: "Roads",
        data: charts.priority_distribution.values,
        backgroundColor: ["#64748B", "#2563EB", "#F59E0B", "#DC2626"],
        borderRadius: 6,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: { y: { beginAtZero: true, ticks: { stepSize: 1 } } },
    },
  });

  const cRun = charts.optimization_comparison.classical;
  const qRun = charts.optimization_comparison.quantum;
  if (!cRun && !qRun) {
    document.getElementById("comparisonEmptyNotice").classList.remove("d-none");
    document.getElementById("optChartWrap").classList.add("d-none");
    return;
  }

  new Chart(document.getElementById("optComparisonChart"), {
    type: "bar",
    data: {
      labels: ["Objective Score", "Total Disruption", "Priority Penalty", "Violations"],
      datasets: [
        {
          label: "Classical Solver",
          data: cRun ? [cRun.objective_score, cRun.total_disruption, cRun.priority_penalty, cRun.constraint_violations] : [0, 0, 0, 0],
          backgroundColor: "#2563EB",
          borderRadius: 5,
        },
        {
          label: "Quantum QAOA",
          data: qRun ? [qRun.objective_score, qRun.total_disruption, qRun.priority_penalty, qRun.constraint_violations] : [0, 0, 0, 0],
          backgroundColor: "#0D9488",
          borderRadius: 5,
        },
      ],
    },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: "bottom" } } },
  });
}

function renderTables(overview) {
  const alertsBody = document.getElementById("alertsTableBody");
  alertsBody.innerHTML = overview.high_priority_alerts.length
    ? overview.high_priority_alerts.map((r) => `
      <tr>
        <td><strong>${escapeHtml(r.road_name)}</strong><div class="text-muted" style="font-size:12px;">${escapeHtml(r.location)}</div></td>
        <td>${conditionBadge(r.road_condition)}</td>
        <td>${priorityBadge(r.priority)}</td>
        <td>${statusBadge(r.maintenance_status)}</td>
      </tr>`).join("")
    : `<tr><td colspan="4" class="text-muted">No pending high-priority alerts.</td></tr>`;

  const upcomingBody = document.getElementById("upcomingTableBody");
  upcomingBody.innerHTML = overview.upcoming_schedules.length
    ? overview.upcoming_schedules.map((s) => `
      <tr>
        <td><strong>${escapeHtml(s.road_name)}</strong></td>
        <td>${escapeHtml(s.maintenance_date)}<div class="text-muted" style="font-size:12px;">${escapeHtml(s.start_time)}-${escapeHtml(s.end_time)}</div></td>
        <td>${escapeHtml(s.assigned_team)}</td>
        <td>${statusBadge(s.schedule_status)}</td>
      </tr>`).join("")
    : `<tr><td colspan="4" class="text-muted">No upcoming schedules yet.</td></tr>`;

  const maintBody = document.getElementById("recentMaintBody");
  maintBody.innerHTML = overview.recent_maintenance.length
    ? overview.recent_maintenance.map((m) => `
      <tr>
        <td><strong>${escapeHtml(m.road_name || "Road #" + m.road_id)}</strong></td>
        <td>${escapeHtml(m.assigned_team)}</td>
        <td>${formatCurrency(m.repair_cost)}</td>
        <td>${statusBadge(m.maintenance_status)}</td>
      </tr>`).join("")
    : `<tr><td colspan="4" class="text-muted">No maintenance activities recorded.</td></tr>`;

  const runsBody = document.getElementById("latestRunsBody");
  runsBody.innerHTML = overview.latest_optimization_results.length
    ? overview.latest_optimization_results.map((run) => `
      <tr>
        <td><strong>${escapeHtml(run.algorithm)}</strong></td>
        <td>${Number(run.objective_score).toFixed(2)}</td>
        <td>${Number(run.execution_time).toFixed(4)}</td>
        <td>${statusBadge(run.feasibility_status)}</td>
      </tr>`).join("")
    : `<tr><td colspan="4" class="text-muted">No optimization runs recorded yet.</td></tr>`;
}
