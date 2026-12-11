let cachedRoads = [];

document.addEventListener("DOMContentLoaded", async () => {
  const user = await ensureAuthenticated(
    "Maintenance Management",
    "Track Active Roadwork, Crew Assignments & Repair Progress"
  );
  if (!user) return;

  await loadFormOptions();
  await loadMaintenanceRecords();

  document.getElementById("mRoadId").addEventListener("change", (e) => {
    const road = cachedRoads.find((r) => String(r.road_id) === e.target.value);
    if (road) {
      document.getElementById("mCost").value = road.repair_cost;
      document.getElementById("mDuration").value = road.repair_duration;
    }
  });

  document.getElementById("maintenanceForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch("/api/maintenance", {
        method: "POST",
        body: JSON.stringify({
          road_id: Number(document.getElementById("mRoadId").value),
          assigned_team: document.getElementById("mTeam").value,
          repair_cost: Number(document.getElementById("mCost").value),
          repair_duration: Number(document.getElementById("mDuration").value),
          maintenance_status: document.getElementById("mStatus").value,
          notes: document.getElementById("mNotes").value.trim(),
        }),
      });
      showToast("Maintenance record saved.", "success");
      document.getElementById("mNotes").value = "";
      await loadMaintenanceRecords();
    } catch (err) {
      showToast(err.message, "error");
    }
  });
});

async function loadFormOptions() {
  const [roadsData, teamsData] = await Promise.all([
    apiFetch("/api/roads"),
    apiFetch("/api/teams"),
  ]);
  cachedRoads = roadsData.roads || [];
  const roadSel = document.getElementById("mRoadId");
  roadSel.innerHTML = cachedRoads.map(
    (r) => `<option value="${r.road_id}">#${r.road_id} ${escapeHtml(r.road_name)} (${escapeHtml(r.maintenance_status)})</option>`
  ).join("");
  if (cachedRoads.length) {
    document.getElementById("mCost").value = cachedRoads[0].repair_cost;
    document.getElementById("mDuration").value = cachedRoads[0].repair_duration;
  }

  const teamSel = document.getElementById("mTeam");
  teamSel.innerHTML = (teamsData.teams || []).map(
    (t) => `<option value="${escapeHtml(t.team_name)}">${escapeHtml(t.team_name)} (${escapeHtml(t.availability_status)})</option>`
  ).join("");
}

async function loadMaintenanceRecords() {
  try {
    const data = await apiFetch("/api/maintenance");
    const items = data.maintenance || [];
    const tbody = document.getElementById("maintenanceTableBody");
    if (!items.length) {
      tbody.innerHTML = `<tr><td colspan="8" class="text-muted">No maintenance records found.</td></tr>`;
      return;
    }
    tbody.innerHTML = items.map((m) => `
      <tr>
        <td>#${m.maintenance_id}</td>
        <td><strong>${escapeHtml(m.road_name || "Road #" + m.road_id)}</strong><div class="text-muted" style="font-size:12px;">${escapeHtml(m.location || "")}</div></td>
        <td>${escapeHtml(m.assigned_team)}</td>
        <td>${formatCurrency(m.repair_cost)}</td>
        <td>${m.repair_duration}h</td>
        <td>${statusBadge(m.maintenance_status)}</td>
        <td>${escapeHtml(m.notes || "-")}</td>
        <td style="white-space:nowrap;">
          <select class="form-control-gov" style="width:auto;display:inline-block;padding:4px 8px;font-size:12px;" onchange="updateMaintenanceStatus(${m.maintenance_id}, this.value)">
            ${["Pending", "Scheduled", "In Progress", "Completed"].map(
              (st) => `<option value="${st}" ${m.maintenance_status === st ? "selected" : ""}>${st}</option>`
            ).join("")}
          </select>
        </td>
      </tr>
    `).join("");
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function updateMaintenanceStatus(id, status) {
  try {
    await apiFetch(`/api/maintenance/${id}`, {
      method: "PUT",
      body: JSON.stringify({ maintenance_status: status }),
    });
    showToast(`Maintenance #${id} updated to ${status}.`, "success");
    await loadMaintenanceRecords();
  } catch (err) {
    showToast(err.message, "error");
  }
}
