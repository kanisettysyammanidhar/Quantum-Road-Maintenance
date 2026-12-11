let generatedSchedulesCache = [];
let allTeamsCache = [];

document.addEventListener("DOMContentLoaded", async () => {
  const mode = document.body.dataset.schedulePage || "results";
  const user = await ensureAuthenticated(
    mode === "generator" ? "Smart Maintenance Scheduling" : "Schedule Results & Lifecycle",
    mode === "generator"
      ? "Configure Budget, Teams, Date Range & Generate Optimized Schedules"
      : "Approve, Edit, Track Progress & Manage Saved Maintenance Schedules"
  );
  if (!user) return;

  if (mode === "generator") {
    await initGeneratorPage();
  } else {
    await initResultsPage();
  }
});

async function initGeneratorPage() {
  const [settingsRes, roadsRes, teamsRes] = await Promise.all([
    apiFetch("/api/settings"),
    apiFetch("/api/roads"),
    apiFetch("/api/teams"),
  ]);
  const s = settingsRes.settings;
  document.getElementById("schedBudget").value = s.default_budget;
  document.getElementById("schedW1").value = s.w1_traffic;
  document.getElementById("schedW2").value = s.w2_cost;
  document.getElementById("schedW3").value = s.w3_priority;
  document.getElementById("schedW4").value = s.w4_conflict;

  const teams = teamsRes.teams || [];
  document.getElementById("schedTeamCheckboxes").innerHTML = teams.map((t) => `
    <label class="status-badge badge-neutral" style="cursor:pointer;padding:6px 10px;border:1px solid var(--border);">
      <input type="checkbox" class="sched-team-chk" value="${t.team_id}" ${t.availability_status === "Available" ? "checked" : ""} />
      ${escapeHtml(t.team_name)} (${escapeHtml(t.availability_status)})
    </label>
  `).join("");

  const roads = (roadsRes.roads || []).filter((r) => r.maintenance_status !== "Completed");
  document.getElementById("schedRoadCheckboxes").innerHTML = roads.map((r, i) => `
    <label class="status-badge badge-neutral" style="cursor:pointer;padding:6px 10px;border:1px solid var(--border);">
      <input type="checkbox" class="sched-road-chk" value="${r.road_id}" ${i < 4 ? "checked" : ""} />
      #${r.road_id} ${escapeHtml(r.road_name)} (${escapeHtml(r.priority)})
    </label>
  `).join("");

  document.getElementById("smartScheduleForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const method = document.getElementById("schedMethod").value;
    const roadIds = Array.from(document.querySelectorAll(".sched-road-chk:checked")).map((c) => Number(c.value));
    const teamIds = Array.from(document.querySelectorAll(".sched-team-chk:checked")).map((c) => Number(c.value));
    if (!roadIds.length || !teamIds.length) {
      showToast("Select at least one road and one maintenance team.", "error");
      return;
    }

    const btn = document.getElementById("generateSchedBtn");
    const orig = btn.innerHTML;
    btn.disabled = true;
    btn.textContent = method === "quantum" ? "Running QAOA Optimizer..." : "Running Classical Optimizer...";

    try {
      const endpoint = method === "quantum" ? "/api/optimize/quantum" : "/api/optimize/classical";
      const res = await apiFetch(endpoint, {
        method: "POST",
        body: JSON.stringify({
          start_date: document.getElementById("schedStartDate").value,
          end_date: document.getElementById("schedEndDate").value,
          budget: Number(document.getElementById("schedBudget").value),
          num_slots: 4,
          w1_traffic: Number(document.getElementById("schedW1").value),
          w2_cost: Number(document.getElementById("schedW2").value),
          w3_priority: Number(document.getElementById("schedW3").value),
          w4_conflict: Number(document.getElementById("schedW4").value),
          road_ids: roadIds,
          team_ids: teamIds,
        }),
      });

      generatedSchedulesCache = res.schedules || [];
      document.getElementById("generatedPreviewWrap").classList.remove("d-none");
      document.getElementById("commitSchedBtn").classList.toggle("d-none", !generatedSchedulesCache.length);
      document.getElementById("generatedMetaBadge").textContent =
        `${res.algorithm} | Obj: ${res.objective_score} | ${res.feasibility_status}`;
      document.getElementById("generatedNotice").textContent = res.notes;

      document.getElementById("generatedTableBody").innerHTML = generatedSchedulesCache.map((item) => `
        <tr>
          <td><strong>${escapeHtml(item.road_name)}</strong></td>
          <td>${escapeHtml(item.location)}</td>
          <td>${priorityBadge(item.priority)}</td>
          <td>${trafficBadge(item.traffic_level)}</td>
          <td>${escapeHtml(item.maintenance_date)}</td>
          <td>${escapeHtml(item.start_time)}</td>
          <td>${escapeHtml(item.end_time)}</td>
          <td>${escapeHtml(item.assigned_team)}</td>
          <td>${formatCurrency(item.estimated_cost)}</td>
          <td>${Number(item.expected_disruption).toFixed(1)}</td>
          <td>${statusBadge(item.schedule_status)}</td>
        </tr>
      `).join("");
      showToast("Schedule generated. Review and click Save to persist.", "success");
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      btn.disabled = false;
      btn.innerHTML = orig;
      if (window.lucide) window.lucide.createIcons();
    }
  });

  document.getElementById("commitSchedBtn").addEventListener("click", async () => {
    if (!generatedSchedulesCache.length) return;
    try {
      await apiFetch("/api/schedules", {
        method: "POST",
        body: JSON.stringify({ schedules: generatedSchedulesCache, force_overwrite: false }),
      });
      showToast("Schedules saved to database!", "success");
      setTimeout(() => { window.location.href = "schedules.html"; }, 600);
    } catch (err) {
      if (err.status === 409 && err.data && err.data.requires_confirmation) {
        if (confirm(`Approved schedule(s) exist for: ${err.data.approved_roads.join(", ")}. Overwrite them?`)) {
          await apiFetch("/api/schedules", {
            method: "POST",
            body: JSON.stringify({ schedules: generatedSchedulesCache, force_overwrite: true }),
          });
          showToast("Approved schedules overwritten and saved.", "success");
          setTimeout(() => { window.location.href = "schedules.html"; }, 600);
        }
      } else {
        showToast(err.message, "error");
      }
    }
  });
}

async function initResultsPage() {
  const teamsRes = await apiFetch("/api/teams");
  allTeamsCache = teamsRes.teams || [];
  document.getElementById("editSchedTeam").innerHTML = allTeamsCache.map(
    (t) => `<option value="${t.team_id}">${escapeHtml(t.team_name)} (${escapeHtml(t.availability_status)})</option>`
  ).join("");

  document.getElementById("filterSchedStatus").addEventListener("change", loadSavedSchedules);
  document.getElementById("closeEditSchedBtn").addEventListener("click", () => {
    document.getElementById("editSchedulePanel").classList.add("d-none");
  });

  document.getElementById("editScheduleForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const id = document.getElementById("editSchedId").value;
    try {
      await apiFetch(`/api/schedules/${id}`, {
        method: "PUT",
        body: JSON.stringify({
          maintenance_date: document.getElementById("editSchedDate").value,
          start_time: document.getElementById("editSchedStart").value,
          end_time: document.getElementById("editSchedEnd").value,
          team_id: document.getElementById("editSchedTeam").value || null,
        }),
      });
      showToast(`Schedule #${id} updated.`, "success");
      document.getElementById("editSchedulePanel").classList.add("d-none");
      await loadSavedSchedules();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  await loadSavedSchedules();
}

async function loadSavedSchedules() {
  const st = document.getElementById("filterSchedStatus").value;
  const qs = st ? `?status=${encodeURIComponent(st)}` : "";
  try {
    const data = await apiFetch(`/api/schedules${qs}`);
    const items = data.schedules || [];
    const tbody = document.getElementById("savedSchedulesBody");
    if (!items.length) {
      tbody.innerHTML = `<tr><td colspan="12" class="text-muted text-center py-4">No saved schedules found.</td></tr>`;
      return;
    }

    tbody.innerHTML = items.map((s) => `
      <tr>
        <td><strong>${escapeHtml(s.road_name)}</strong><div class="text-muted" style="font-size:11px;">${escapeHtml(s.optimization_method)}</div></td>
        <td>${escapeHtml(s.location)}</td>
        <td>${priorityBadge(s.priority)}</td>
        <td>${trafficBadge(s.traffic_level)}</td>
        <td>${escapeHtml(s.maintenance_date)}</td>
        <td>${escapeHtml(s.start_time)}</td>
        <td>${escapeHtml(s.end_time)}</td>
        <td>${escapeHtml(s.assigned_team)}</td>
        <td>${formatCurrency(s.estimated_cost)}</td>
        <td>${Number(s.expected_disruption).toFixed(1)}</td>
        <td>${statusBadge(s.schedule_status)}</td>
        <td style="white-space:nowrap;">
          ${s.schedule_status === "Recommended" ? `<button class="btn-gov btn-gov-success btn-sm" onclick="setSchedStatus(${s.schedule_id}, 'Approved')">Approve</button>` : ""}
          ${s.schedule_status === "Approved" ? `<button class="btn-gov btn-gov-secondary btn-sm" onclick="setSchedStatus(${s.schedule_id}, 'In Progress')">Start</button>` : ""}
          ${s.schedule_status === "In Progress" ? `<button class="btn-gov btn-gov-success btn-sm" onclick="setSchedStatus(${s.schedule_id}, 'Completed')">Complete</button>` : ""}
          <button class="btn-gov btn-gov-outline btn-sm" onclick='openEditSchedule(${JSON.stringify(s)})'>Edit</button>
          ${s.schedule_status !== "Cancelled" && s.schedule_status !== "Completed" ? `<button class="btn-gov btn-gov-danger btn-sm" onclick="setSchedStatus(${s.schedule_id}, 'Cancelled')">Cancel</button>` : ""}
        </td>
      </tr>
    `).join("");
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function setSchedStatus(id, status) {
  try {
    await apiFetch(`/api/schedules/${id}`, {
      method: "PUT",
      body: JSON.stringify({ schedule_status: status }),
    });
    showToast(`Schedule #${id} marked ${status}.`, "success");
    await loadSavedSchedules();
  } catch (err) {
    showToast(err.message, "error");
  }
}

function openEditSchedule(s) {
  document.getElementById("editSchedulePanel").classList.remove("d-none");
  document.getElementById("editSchedIdLabel").textContent = s.schedule_id;
  document.getElementById("editSchedId").value = s.schedule_id;
  document.getElementById("editSchedDate").value = s.maintenance_date;
  document.getElementById("editSchedStart").value = s.start_time;
  document.getElementById("editSchedEnd").value = s.end_time;
  if (s.team_id) document.getElementById("editSchedTeam").value = String(s.team_id);
  document.getElementById("editSchedulePanel").scrollIntoView({ behavior: "smooth" });
}
