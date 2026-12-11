let latestOptSchedules = [];

document.addEventListener("DOMContentLoaded", async () => {
  const mode = document.body.dataset.optMode || "quantum";
  const isQuantum = mode === "quantum";
  const user = await ensureAuthenticated(
    isQuantum ? "Quantum QAOA Optimization" : "Classical Baseline Optimization",
    isQuantum
      ? "QUBO Formulation & Qiskit AerSimulator QAOA Execution"
      : "Deterministic Branch-and-Bound Optimization Baseline"
  );
  if (!user) return;

  await loadOptimizationDefaults(isQuantum);

  document.getElementById("optForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const selectedRoadIds = Array.from(document.querySelectorAll(".opt-road-chk:checked")).map((el) => Number(el.value));
    if (!selectedRoadIds.length) {
      showToast("Select at least one road to optimize.", "error");
      return;
    }

    const btn = document.getElementById("runOptBtn");
    const origHtml = btn.innerHTML;
    btn.disabled = true;
    btn.textContent = isQuantum ? "Running Qiskit QAOA Simulator..." : "Running Classical Solver...";

    try {
      const payload = {
        start_date: document.getElementById("optStartDate").value,
        end_date: document.getElementById("optEndDate").value,
        budget: Number(document.getElementById("optBudget").value),
        num_slots: Number(document.getElementById("optSlots").value),
        w1_traffic: Number(document.getElementById("w1").value),
        w2_cost: Number(document.getElementById("w2").value),
        w3_priority: Number(document.getElementById("w3").value),
        w4_conflict: Number(document.getElementById("w4").value),
        road_ids: selectedRoadIds,
      };
      if (isQuantum) {
        payload.qaoa_reps = Number(document.getElementById("optReps").value);
        payload.max_qaoa_roads = Math.min(4, selectedRoadIds.length);
      }

      const endpoint = isQuantum ? "/api/optimize/quantum" : "/api/optimize/classical";
      const res = await apiFetch(endpoint, { method: "POST", body: JSON.stringify(payload) });
      renderOptimizationResult(res, isQuantum);
      showToast(`${res.algorithm} completed in ${res.execution_time}s.`, "success");
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      btn.disabled = false;
      btn.innerHTML = origHtml;
      if (window.lucide) window.lucide.createIcons();
    }
  });

  document.getElementById("saveOptSchedulesBtn").addEventListener("click", async () => {
    if (!latestOptSchedules.length) return;
    await saveSchedulesWithConfirmation(latestOptSchedules);
  });
});

async function loadOptimizationDefaults(isQuantum) {
  try {
    const [settingsRes, roadsRes] = await Promise.all([
      apiFetch("/api/settings"),
      apiFetch("/api/roads"),
    ]);
    const s = settingsRes.settings;
    document.getElementById("optBudget").value = s.default_budget;
    document.getElementById("w1").value = s.w1_traffic;
    document.getElementById("w2").value = s.w2_cost;
    document.getElementById("w3").value = s.w3_priority;
    document.getElementById("w4").value = s.w4_conflict;
    if (isQuantum && document.getElementById("optReps")) {
      document.getElementById("optReps").value = String(Math.min(2, s.qaoa_reps || 1));
    }

    const roads = (roadsRes.roads || []).filter((r) => r.maintenance_status !== "Completed");
    const box = document.getElementById("roadCheckboxes");
    const defaultSelectCount = isQuantum ? Math.min(4, roads.length) : Math.min(6, roads.length);
    box.innerHTML = roads.map((r, idx) => `
      <label class="status-badge badge-neutral" style="cursor:pointer;padding:6px 10px;border:1px solid var(--border);">
        <input type="checkbox" class="opt-road-chk" value="${r.road_id}" ${idx < defaultSelectCount ? "checked" : ""} />
        #${r.road_id} ${escapeHtml(r.road_name)} (${escapeHtml(r.priority)}, ${r.repair_duration}h)
      </label>
    `).join("");
  } catch (err) {
    showToast(err.message, "error");
  }
}

function renderOptimizationResult(res, isQuantum) {
  latestOptSchedules = res.schedules || [];
  document.getElementById("optResultSection").classList.remove("d-none");
  const saveBtn = document.getElementById("saveOptSchedulesBtn");
  if (latestOptSchedules.length) saveBtn.classList.remove("d-none");

  const qInfo = res.qaoa_info;
  document.getElementById("optMetricsGrid").innerHTML = `
    <div class="kpi-card"><div><div class="kpi-label">Objective Score</div><div class="kpi-value">${res.objective_score}</div></div><div class="kpi-icon kpi-blue"><i data-lucide="target"></i></div></div>
    <div class="kpi-card"><div><div class="kpi-label">Total Disruption</div><div class="kpi-value">${res.total_disruption}</div></div><div class="kpi-icon kpi-orange"><i data-lucide="activity"></i></div></div>
    <div class="kpi-card"><div><div class="kpi-label">Total Repair Cost</div><div class="kpi-value" style="font-size:19px;">${formatCurrency(res.total_cost)}</div></div><div class="kpi-icon kpi-teal"><i data-lucide="indian-rupee"></i></div></div>
    <div class="kpi-card"><div><div class="kpi-label">Execution Time</div><div class="kpi-value">${res.execution_time}s</div></div><div class="kpi-icon kpi-blue"><i data-lucide="timer"></i></div></div>
    <div class="kpi-card"><div><div class="kpi-label">Feasibility</div><div class="kpi-value" style="font-size:16px;">${statusBadge(res.feasibility_status)}</div></div><div class="kpi-icon ${res.is_feasible ? "kpi-green" : "kpi-red"}"><i data-lucide="shield-check"></i></div></div>
    ${isQuantum && qInfo ? `<div class="kpi-card"><div><div class="kpi-label">QAOA Circuit</div><div class="kpi-value" style="font-size:17px;">${qInfo.qubits} Qubits (p=${qInfo.reps})</div></div><div class="kpi-icon kpi-teal"><i data-lucide="cpu"></i></div></div>` : ""}
  `;

  const noticeBox = document.getElementById("optNoticeBox");
  noticeBox.className = `gov-alert ${res.is_feasible ? "gov-alert-success" : "gov-alert-warning"}`;
  noticeBox.innerHTML = `<div><strong>${escapeHtml(res.algorithm)}:</strong> ${escapeHtml(res.notes)}${
    res.deferred_roads && res.deferred_roads.length
      ? `<br/><strong>Deferred Roads:</strong> ${res.deferred_roads.map((d) => escapeHtml(d.road_name)).join(", ")}`
      : ""
  }</div>`;

  const tbody = document.getElementById("optScheduleBody");
  tbody.innerHTML = latestOptSchedules.length
    ? latestOptSchedules.map((s) => `
      <tr>
        <td><strong>${escapeHtml(s.road_name)}</strong><div class="text-muted" style="font-size:12px;">${escapeHtml(s.location)}</div></td>
        <td>${priorityBadge(s.priority)}</td>
        <td>${trafficBadge(s.traffic_level)}</td>
        <td>${escapeHtml(s.maintenance_date)}</td>
        <td>${escapeHtml(s.start_time)}-${escapeHtml(s.end_time)}<div class="text-muted" style="font-size:11px;">${escapeHtml(s.slot_label)}</div></td>
        <td>${escapeHtml(s.assigned_team)}</td>
        <td>${formatCurrency(s.estimated_cost)}</td>
        <td>${Number(s.expected_disruption).toFixed(1)}</td>
        <td style="max-width:300px;font-size:12.5px;">${escapeHtml(s.explanation)}</td>
      </tr>`).join("")
    : `<tr><td colspan="9" class="text-muted">No feasible schedule items produced.</td></tr>`;

  if (window.lucide) window.lucide.createIcons();
}

async function saveSchedulesWithConfirmation(schedules) {
  try {
    await apiFetch("/api/schedules", {
      method: "POST",
      body: JSON.stringify({ schedules, force_overwrite: false }),
    });
    showToast("Recommended schedules saved to database.", "success");
  } catch (err) {
    if (err.status === 409 && err.data && err.data.requires_confirmation) {
      const ok = confirm(
        `Approved schedule(s) exist for: ${err.data.approved_roads.join(", ")}.\n\n` +
        "Do you want to overwrite the existing Approved schedule(s)?"
      );
      if (ok) {
        await apiFetch("/api/schedules", {
          method: "POST",
          body: JSON.stringify({ schedules, force_overwrite: true }),
        });
        showToast("Schedules saved (Approved schedules overwritten).", "success");
      }
    } else {
      showToast(err.message, "error");
    }
  }
}
