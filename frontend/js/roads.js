document.addEventListener("DOMContentLoaded", async () => {
  const isFormPage = Boolean(document.getElementById("roadForm"));
  const user = await ensureAuthenticated(
    isFormPage ? "Add / Edit Road" : "Road Data Management",
    "Manage Road Conditions, Priorities, Emergency Routes & Conflict Constraints"
  );
  if (!user) return;

  if (isFormPage) {
    await initRoadFormPage();
  } else {
    await initRoadListPage();
  }
});

async function initRoadListPage() {
  const searchEl = document.getElementById("searchRoad");
  const trafficEl = document.getElementById("filterTraffic");
  const condEl = document.getElementById("filterCondition");
  const prioEl = document.getElementById("filterPriority");

  const reload = () => loadRoadsTable({
    search: searchEl.value.trim(),
    traffic_level: trafficEl.value,
    road_condition: condEl.value,
    priority: prioEl.value,
  });

  searchEl.addEventListener("input", reload);
  trafficEl.addEventListener("change", reload);
  condEl.addEventListener("change", reload);
  prioEl.addEventListener("change", reload);

  document.getElementById("addConflictBtn").addEventListener("click", async () => {
    const rA = document.getElementById("conflictRoadA").value;
    const rB = document.getElementById("conflictRoadB").value;
    if (!rA || !rB || rA === rB) {
      showToast("Please select two distinct roads for a conflict constraint.", "error");
      return;
    }
    try {
      await apiFetch("/api/constraints", {
        method: "POST",
        body: JSON.stringify({ road_id: Number(rA), constraint_type: "conflict_road", constraint_value: String(rB) }),
      });
      await apiFetch("/api/constraints", {
        method: "POST",
        body: JSON.stringify({ road_id: Number(rB), constraint_type: "conflict_road", constraint_value: String(rA) }),
      });
      showToast("Conflicting closure constraint added.", "success");
      await loadConstraints();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  await reload();
  await loadConstraints();
}

async function loadRoadsTable(filters = {}) {
  const params = new URLSearchParams();
  Object.entries(filters).forEach(([k, v]) => {
    if (v) params.set(k, v);
  });

  try {
    const data = await apiFetch(`/api/roads?${params.toString()}`);
    const tbody = document.getElementById("roadsTableBody");
    const roads = data.roads || [];

    if (!roads.length) {
      tbody.innerHTML = `<tr><td colspan="12" class="text-muted text-center py-4">No roads match the current filter.</td></tr>`;
      return;
    }

    tbody.innerHTML = roads.map((r) => `
      <tr>
        <td>#${r.road_id}</td>
        <td><strong>${escapeHtml(r.road_name)}</strong></td>
        <td>${escapeHtml(r.location)}<div class="text-muted" style="font-size:12px;">${escapeHtml(r.area)}</div></td>
        <td>${conditionBadge(r.road_condition)}</td>
        <td>${trafficBadge(r.traffic_level)}</td>
        <td>${priorityBadge(r.priority)}</td>
        <td>${formatCurrency(r.repair_cost)}</td>
        <td>${r.repair_duration}h</td>
        <td>${escapeHtml(r.preferred_team)}</td>
        <td>${r.emergency_route ? '<span class="status-badge badge-danger">Yes</span>' : '<span class="status-badge badge-neutral">No</span>'}</td>
        <td>${statusBadge(r.maintenance_status)}</td>
        <td style="white-space:nowrap;">
          <a href="road_form.html?id=${r.road_id}" class="btn-gov btn-gov-outline btn-sm">Edit</a>
          <button type="button" class="btn-gov btn-gov-danger btn-sm" onclick="deleteRoad(${r.road_id}, '${escapeHtml(r.road_name)}')">Delete</button>
        </td>
      </tr>
    `).join("");

    // Populate conflict dropdowns on initial full load
    const selA = document.getElementById("conflictRoadA");
    const selB = document.getElementById("conflictRoadB");
    if (selA && selB && !selA.options.length) {
      const opts = roads.map((r) => `<option value="${r.road_id}">#${r.road_id} ${escapeHtml(r.road_name)}</option>`).join("");
      selA.innerHTML = opts;
      selB.innerHTML = opts;
      if (roads.length > 1) selB.selectedIndex = 1;
    }
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function deleteRoad(roadId, roadName) {
  if (!confirm(`Delete road "${roadName}" (#${roadId})? Associated schedules and traffic records will also be removed.`)) {
    return;
  }
  try {
    await apiFetch(`/api/roads/${roadId}`, { method: "DELETE" });
    showToast(`Deleted "${roadName}".`, "success");
    await loadRoadsTable();
    await loadConstraints();
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function loadConstraints() {
  try {
    const data = await apiFetch("/api/constraints");
    const tbody = document.getElementById("constraintsTableBody");
    const items = data.constraints || [];
    tbody.innerHTML = items.length
      ? items.map((c) => `
        <tr>
          <td>#${c.constraint_id}</td>
          <td><strong>${escapeHtml(c.road_name || "Road #" + c.road_id)}</strong></td>
          <td><code>${escapeHtml(c.constraint_type)}</code></td>
          <td>${escapeHtml(c.constraint_value)}</td>
          <td><button class="btn-gov btn-gov-outline btn-sm" onclick="removeConstraint(${c.constraint_id})">Remove</button></td>
        </tr>`).join("")
      : `<tr><td colspan="5" class="text-muted">No constraints recorded.</td></tr>`;
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function removeConstraint(cid) {
  try {
    await apiFetch(`/api/constraints/${cid}`, { method: "DELETE" });
    showToast("Constraint removed.", "success");
    await loadConstraints();
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function initRoadFormPage() {
  const params = new URLSearchParams(window.location.search);
  const roadId = params.get("id");
  const errorBox = document.getElementById("roadFormError");

  let roadMapCtrl = null;
  if (typeof initLiveMap === "function" && document.getElementById("roadFormMap")) {
    roadMapCtrl = initLiveMap("roadFormMap", { zoom: 12, fitBounds: false });
    if (roadMapCtrl) {
      roadMapCtrl.map.on("click", (e) => {
        document.getElementById("roadLat").value = e.latlng.lat.toFixed(5);
        document.getElementById("roadLng").value = e.latlng.lng.toFixed(5);
        roadMapCtrl.setPickerPin(e.latlng.lat, e.latlng.lng, "Selected Road Position", false);
      });
    }
  }

  let roadAddrTimer = null;
  const roadLocEl = document.getElementById("roadLocation");
  const roadHintEl = document.getElementById("roadGeocodeHint");

  async function locateRoadAddress(showNotFound = false) {
    const q = roadLocEl.value.trim();
    if (q.length < 3 || typeof geocodeAddress !== "function") return;
    if (roadHintEl) roadHintEl.textContent = "Locating address on map...";
    const match = await geocodeAddress(q);
    if (match && roadMapCtrl) {
      document.getElementById("roadLat").value = match.latitude.toFixed(5);
      document.getElementById("roadLng").value = match.longitude.toFixed(5);
      roadMapCtrl.setPickerPin(match.latitude, match.longitude, match.label, true);
      if (roadHintEl) {
        roadHintEl.innerHTML = `<span style="color:var(--success);font-weight:600;">Located (${escapeHtml(match.source)}):</span> ${escapeHtml(match.label)}`;
      }
    } else if (roadHintEl) {
      roadHintEl.textContent = showNotFound ? "Address not found automatically; click on the map to pin." : "";
    }
  }

  roadLocEl.addEventListener("input", () => {
    clearTimeout(roadAddrTimer);
    roadAddrTimer = setTimeout(() => locateRoadAddress(false), 650);
  });
  const locBtn = document.getElementById("locateRoadAddrBtn");
  if (locBtn) {
    locBtn.addEventListener("click", () => {
      clearTimeout(roadAddrTimer);
      locateRoadAddress(true);
    });
  }
  function syncRoadCoords() {
    const lat = parseFloat(document.getElementById("roadLat").value);
    const lng = parseFloat(document.getElementById("roadLng").value);
    if (!Number.isNaN(lat) && !Number.isNaN(lng) && roadMapCtrl) {
      roadMapCtrl.setPickerPin(lat, lng, roadLocEl.value.trim() || "Road Position", true);
    }
  }
  document.getElementById("roadLat").addEventListener("change", syncRoadCoords);
  document.getElementById("roadLng").addEventListener("change", syncRoadCoords);

  // Populate teams dropdown
  try {
    const teamData = await apiFetch("/api/teams");
    const teamSelect = document.getElementById("preferredTeam");
    teamSelect.innerHTML = (teamData.teams || []).map(
      (t) => `<option value="${escapeHtml(t.team_name)}">${escapeHtml(t.team_name)} (${escapeHtml(t.availability_status)})</option>`
    ).join("");
  } catch {
    // Keep fallback option
  }

  if (roadId) {
    document.getElementById("roadFormHeading").innerHTML = `<i data-lucide="edit-3"></i> Edit Road #${escapeHtml(roadId)}`;
    if (window.lucide) window.lucide.createIcons();
    try {
      const res = await apiFetch(`/api/roads/${roadId}`);
      const r = res.road;
      document.getElementById("roadIdField").value = r.road_id;
      document.getElementById("roadName").value = r.road_name;
      document.getElementById("roadLocation").value = r.location;
      document.getElementById("roadArea").value = r.area;
      document.getElementById("roadCondition").value = r.road_condition;
      document.getElementById("trafficLevel").value = r.traffic_level;
      document.getElementById("roadPriority").value = r.priority;
      document.getElementById("repairCost").value = r.repair_cost;
      document.getElementById("repairDuration").value = r.repair_duration;
      document.getElementById("preferredTeam").value = r.preferred_team;
      document.getElementById("emergencyRoute").value = r.emergency_route ? "true" : "false";
      document.getElementById("maintenanceStatus").value = r.maintenance_status;
      document.getElementById("roadLat").value = Number(r.latitude || 12.9716).toFixed(5);
      document.getElementById("roadLng").value = Number(r.longitude || 77.5946).toFixed(5);
      if (roadMapCtrl && r.latitude && r.longitude) {
        roadMapCtrl.setPickerPin(r.latitude, r.longitude, r.road_name, true);
      }
    } catch (err) {
      errorBox.textContent = err.message;
      errorBox.classList.remove("d-none");
    }
  }

  document.getElementById("roadForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    errorBox.classList.add("d-none");

    const payload = {
      road_name: document.getElementById("roadName").value.trim(),
      location: document.getElementById("roadLocation").value.trim(),
      area: document.getElementById("roadArea").value.trim(),
      road_condition: document.getElementById("roadCondition").value,
      traffic_level: document.getElementById("trafficLevel").value,
      priority: document.getElementById("roadPriority").value,
      repair_cost: Number(document.getElementById("repairCost").value),
      repair_duration: Number(document.getElementById("repairDuration").value),
      preferred_team: document.getElementById("preferredTeam").value,
      emergency_route: document.getElementById("emergencyRoute").value === "true",
      maintenance_status: document.getElementById("maintenanceStatus").value,
      latitude: Number(document.getElementById("roadLat").value || 12.9716),
      longitude: Number(document.getElementById("roadLng").value || 77.5946),
    };

    try {
      if (roadId) {
        await apiFetch(`/api/roads/${roadId}`, { method: "PUT", body: JSON.stringify(payload) });
        showToast("Road updated successfully.", "success");
      } else {
        await apiFetch("/api/roads", { method: "POST", body: JSON.stringify(payload) });
        showToast("New road added successfully.", "success");
      }
      setTimeout(() => { window.location.href = "roads.html"; }, 500);
    } catch (err) {
      errorBox.textContent = err.message;
      errorBox.classList.remove("d-none");
    }
  });
}
