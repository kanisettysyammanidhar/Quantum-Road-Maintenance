let simRoadList = [];

document.addEventListener("DOMContentLoaded", async () => {
  const user = await ensureAuthenticated(
    "What-If Simulation",
    "Test Budget Cuts, Traffic Surges, Priority Shifts & Crew Shortages"
  );
  if (!user) return;

  await loadSimulationSetup();

  document.getElementById("simForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = document.getElementById("runSimBtn");
    const orig = btn.innerHTML;
    btn.disabled = true;
    btn.textContent = "Simulating Scenario...";

    const roadOverrides = {};
    simRoadList.forEach((r) => {
      const tVal = document.getElementById(`simTraffic_${r.road_id}`).value;
      const pVal = document.getElementById(`simPrio_${r.road_id}`).value;
      roadOverrides[r.road_id] = { traffic_level: tVal, priority: pVal };
    });

    try {
      const res = await apiFetch("/api/optimize/what-if", {
        method: "POST",
        body: JSON.stringify({
          method: document.getElementById("simMethod").value,
          base_budget: Number(document.getElementById("simBaseBudget").value),
          new_budget: Number(document.getElementById("simNewBudget").value),
          new_team_count: Number(document.getElementById("simTeams").value),
          new_num_slots: Number(document.getElementById("simSlots").value),
          road_ids: simRoadList.map((r) => r.road_id),
          road_overrides: roadOverrides,
        }),
      });
      renderSimResults(res);
      showToast("What-If simulation completed.", "success");
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      btn.disabled = false;
      btn.innerHTML = orig;
      if (window.lucide) window.lucide.createIcons();
    }
  });
});

async function loadSimulationSetup() {
  const [roadsRes, settingsRes] = await Promise.all([
    apiFetch("/api/roads"),
    apiFetch("/api/settings"),
  ]);
  document.getElementById("simBaseBudget").value = settingsRes.settings.default_budget;

  const candidate = (roadsRes.roads || []).filter((r) => r.maintenance_status !== "Completed");
  simRoadList = candidate.slice(0, 4);

  document.getElementById("simOverridesBody").innerHTML = simRoadList.map((r) => `
    <tr>
      <td><strong>${escapeHtml(r.road_name)}</strong> (${formatCurrency(r.repair_cost)})</td>
      <td>${trafficBadge(r.traffic_level)}</td>
      <td>
        <select id="simTraffic_${r.road_id}" class="form-control-gov" style="padding:4px 8px;">
          ${["Low", "Medium", "High"].map((lvl) => `<option value="${lvl}" ${r.traffic_level === lvl ? "selected" : ""}>${lvl}</option>`).join("")}
        </select>
      </td>
      <td>${priorityBadge(r.priority)}</td>
      <td>
        <select id="simPrio_${r.road_id}" class="form-control-gov" style="padding:4px 8px;">
          ${["Low", "Medium", "High", "Emergency"].map((pr) => `<option value="${pr}" ${r.priority === pr ? "selected" : ""}>${pr}</option>`).join("")}
        </select>
      </td>
    </tr>
  `).join("");
}

function renderSimResults(res) {
  document.getElementById("simResultsSection").classList.remove("d-none");
  const prev = res.previous_schedule;
  const next = res.new_schedule;
  const d = res.deltas;

  const fmtDelta = (val, suffix = "") => (val > 0 ? `+${val}${suffix}` : `${val}${suffix}`);

  document.getElementById("simDeltaCards").innerHTML = `
    <div class="kpi-card"><div><div class="kpi-label">Objective Score Change</div><div class="kpi-value">${fmtDelta(d.objective_score_change)}</div></div><div class="kpi-icon kpi-blue"><i data-lucide="trending-up"></i></div></div>
    <div class="kpi-card"><div><div class="kpi-label">Traffic Disruption Change</div><div class="kpi-value">${fmtDelta(d.disruption_change)}</div></div><div class="kpi-icon kpi-orange"><i data-lucide="activity"></i></div></div>
    <div class="kpi-card"><div><div class="kpi-label">Repair Cost Change</div><div class="kpi-value" style="font-size:18px;">${fmtDelta(d.cost_change)} INR</div></div><div class="kpi-icon kpi-teal"><i data-lucide="indian-rupee"></i></div></div>
    <div class="kpi-card"><div><div class="kpi-label">New Scenario Feasibility</div><div class="kpi-value" style="font-size:16px;">${statusBadge(next.feasibility_status)}</div></div><div class="kpi-icon ${next.is_feasible ? "kpi-green" : "kpi-red"}"><i data-lucide="shield-check"></i></div></div>
  `;

  document.getElementById("prevBadge").textContent = `Obj: ${prev.objective_score} | ${prev.schedules.length} Scheduled`;
  document.getElementById("newBadge").textContent = `Obj: ${next.objective_score} | ${next.schedules.length} Scheduled`;

  const fillBody = (elId, list, deferred) => {
    let html = list.map((s) => `
      <tr>
        <td><strong>${escapeHtml(s.road_name)}</strong></td>
        <td>${escapeHtml(s.maintenance_date)}<div class="text-muted" style="font-size:11px;">${escapeHtml(s.start_time)}-${escapeHtml(s.end_time)}</div></td>
        <td>${escapeHtml(s.assigned_team)}</td>
        <td>${formatCurrency(s.estimated_cost)}</td>
      </tr>
    `).join("");
    if (deferred && deferred.length) {
      html += deferred.map((df) => `
        <tr style="background:#FEF3C7;">
          <td><strong>${escapeHtml(df.road_name)}</strong></td>
          <td colspan="3"><span class="status-badge badge-warning">Deferred</span> ${escapeHtml(df.reason)}</td>
        </tr>
      `).join("");
    }
    document.getElementById(elId).innerHTML = html || `<tr><td colspan="4" class="text-muted">No scheduled jobs.</td></tr>`;
  };

  fillBody("prevSchedBody", prev.schedules, prev.deferred_roads);
  fillBody("newSchedBody", next.schedules, next.deferred_roads);

  if (window.lucide) window.lucide.createIcons();
}
