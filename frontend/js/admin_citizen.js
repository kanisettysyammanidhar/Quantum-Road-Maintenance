let adminFullMapCtrl = null;
let adminTeamsCache = [];
let adminReportsCache = [];

document.addEventListener("DOMContentLoaded", async () => {
  const mode = document.body.dataset.adminCitizen || "map";
  const user = await ensureAuthenticated(
    mode === "map" ? "Admin Interactive Map & Complaints" : "Registered Users & Citizen Activity",
    mode === "map"
      ? "4-Layer Map, Complaint Verification, Team Assignment & Live Location Control"
      : "View All Registered Citizen Accounts, Login Activity & Submitted Reports"
  );
  if (!user) return;

  if (mode === "map") {
    adminFullMapCtrl = initLiveMap("adminFullLiveMap", { zoom: 12 });
    try {
      const tRes = await apiFetch("/api/teams");
      adminTeamsCache = tRes.teams || [];
    } catch {
      adminTeamsCache = [];
    }

    document.getElementById("mapFilterStatus").addEventListener("change", loadAdminMapAndReports);
    document.getElementById("mapFilterPriority").addEventListener("change", loadAdminMapAndReports);
    document.getElementById("adminComplaintSearch").addEventListener("input", loadAdminMapAndReports);
    document.getElementById("refreshLiveSessionsBtn").addEventListener("click", loadAdminMapAndReports);

    // Layer toggles
    const layerMap = {
      lyrComplaints: "complaints",
      lyrDamaged: "roads",
      lyrLiveCitizens: "liveCitizens",
      lyrScheduled: "scheduled",
      lyrCompleted: "completed",
    };
    Object.entries(layerMap).forEach(([chkId, layerName]) => {
      const el = document.getElementById(chkId);
      if (el) {
        el.addEventListener("change", () => {
          if (adminFullMapCtrl) adminFullMapCtrl.setLayerVisible(layerName, el.checked);
        });
      }
    });

    await loadAdminMapAndReports();
  } else {
    await loadAdminUsersView();
  }
});

async function loadAdminMapAndReports() {
  const status = document.getElementById("mapFilterStatus").value;
  const priority = document.getElementById("mapFilterPriority").value;
  const search = document.getElementById("adminComplaintSearch").value.trim();

  const params = new URLSearchParams();
  if (status) params.set("status", status);
  if (priority) params.set("priority", priority);
  if (search) params.set("search", search);

  try {
    const [mapData, sessionsRes] = await Promise.all([
      apiFetch(`/api/admin/map/complaints?${params.toString()}`),
      apiFetch("/api/admin/location/sessions"),
    ]);

    adminReportsCache = mapData.complaints || [];
    if (adminFullMapCtrl) {
      adminFullMapCtrl.renderAdminLayers(mapData, (rep) => inspectComplaint(rep.report_id));
    }

    renderActiveLiveSessions(sessionsRes.sessions || []);

function openAdminPhotoViewer(photoUrl, titleText = "Road Damage Photograph") {
  let modal = document.getElementById("adminPhotoViewerModal");
  if (!modal) {
    modal = document.createElement("div");
    modal.id = "adminPhotoViewerModal";
    modal.style.cssText =
      "position:fixed;inset:0;z-index:9999;background:rgba(15,23,42,0.82);display:none;align-items:center;justify-content:center;padding:16px;";
    modal.innerHTML = `
      <div style="background:#fff;border-radius:12px;max-width:760px;width:100%;overflow:hidden;box-shadow:0 20px 45px rgba(0,0,0,0.35);">
        <div style="display:flex;align-items:center;justify-content:space-between;padding:12px 16px;border-bottom:1px solid #E2E8F0;background:#F8FAFC;">
          <strong id="adminPhotoViewerTitle" style="font-size:14px;color:#0F172A;"></strong>
          <div style="display:flex;gap:8px;align-items:center;">
            <a id="adminPhotoViewerRaw" href="#" target="_blank" class="btn-gov btn-gov-outline btn-sm">Open Full Size</a>
            <button type="button" id="adminPhotoViewerClose" class="btn-gov btn-gov-danger btn-sm">Close</button>
          </div>
        </div>
        <div style="padding:14px;background:#0F172A;text-align:center;">
          <img id="adminPhotoViewerImg" src="" alt="Road Damage" style="max-width:100%;max-height:72vh;border-radius:8px;object-fit:contain;" />
        </div>
      </div>
    `;
    document.body.appendChild(modal);
    modal.addEventListener("click", (ev) => {
      if (ev.target === modal) modal.style.display = "none";
    });
    modal.querySelector("#adminPhotoViewerClose").addEventListener("click", () => {
      modal.style.display = "none";
    });
  }
  modal.querySelector("#adminPhotoViewerTitle").textContent = titleText;
  modal.querySelector("#adminPhotoViewerImg").src = photoUrl;
  modal.querySelector("#adminPhotoViewerRaw").href = photoUrl;
  modal.style.display = "flex";
}

function renderReportPhotoThumb(r) {
  const urls = r.photo_urls || [];
  if (!urls.length) {
    return '<span class="text-muted" style="font-size:11.5px;">No photo</span>';
  }
  const title = `${r.complaint_id || "Complaint"} — ${r.road_name || r.title || "Road Photo"}`;
  const first = urls[0];
  const extra = urls.length > 1 ? `<span class="badge-gov badge-blue" style="font-size:10px;margin-left:4px;">+${urls.length - 1}</span>` : "";
  return `
    <div style="display:flex;align-items:center;gap:4px;">
      <button type="button" onclick="openAdminPhotoViewer('${escapeHtml(first)}', '${escapeHtml(title)}')" style="border:none;background:transparent;padding:0;cursor:pointer;" title="Click to inspect road photo">
        <img src="${escapeHtml(first)}" alt="Road photo" style="width:58px;height:44px;object-fit:cover;border-radius:6px;border:1px solid #CBD5E1;display:block;" />
      </button>
      ${extra}
    </div>
  `;
}

    const tbody = document.getElementById("adminReportsTableBody");
    tbody.innerHTML = adminReportsCache.length
      ? adminReportsCache.map((r) => `
        <tr>
          <td><code>${escapeHtml(r.complaint_id)}</code><div class="text-muted" style="font-size:11px;">${escapeHtml((r.created_at || "").slice(0, 10))}</div></td>
          <td><strong>${escapeHtml(r.road_name || r.title)}</strong><div class="text-muted" style="font-size:11.5px;">${escapeHtml(r.address)}</div></td>
          <td>${escapeHtml(r.reporter_name || "-")}<div class="text-muted" style="font-size:11px;">${escapeHtml(r.reporter_phone || "")}</div></td>
          <td>${escapeHtml(r.issue_type)}</td>
          <td>${renderReportPhotoThumb(r)}</td>
          <td>${priorityBadge(r.priority)}</td>
          <td>${statusBadge(r.status)}</td>
          <td>${escapeHtml(r.assigned_team_name || "Unassigned")}</td>
          <td style="white-space:nowrap;">
            <button type="button" class="btn-gov btn-gov-primary btn-sm" onclick="focusComplaintOnMap(${r.report_id})">Focus &amp; Review</button>
          </td>
        </tr>`).join("")
      : `<tr><td colspan="9" class="text-muted text-center py-4">No complaints match your filter/search.</td></tr>`;
  } catch (err) {
    showToast(err.message, "error");
  }
}

function focusComplaintOnMap(reportId) {
  const rep = adminReportsCache.find((r) => r.report_id === reportId);
  if (rep && adminFullMapCtrl) {
    adminFullMapCtrl.map.flyTo([rep.latitude, rep.longitude], 15, { duration: 0.6 });
  }
  inspectComplaint(reportId);
}

function inspectComplaint(reportId) {
  const r = adminReportsCache.find((item) => item.report_id === reportId);
  const panel = document.getElementById("complaintInspectorPanel");
  if (!r || !panel) return;

  const photoTitle = `${r.complaint_id || "Complaint"} — ${r.road_name || r.title || "Road Photo"}`;
  const photos = (r.photo_urls || []).map(
    (u, idx) => `
      <button type="button" onclick="openAdminPhotoViewer('${escapeHtml(u)}', '${escapeHtml(photoTitle)} (Photo ${idx + 1})')" style="border:none;background:transparent;padding:0;cursor:pointer;" title="Click to enlarge and verify">
        <img src="${escapeHtml(u)}" alt="Road Damage Photo ${idx + 1}" style="width:118px;height:86px;object-fit:cover;border-radius:8px;border:2px solid #CBD5E1;display:block;" />
      </button>`
  ).join("");

  const teamOptions = `<option value="">-- Unassigned --</option>` +
    adminTeamsCache.map(
      (t) => `<option value="${t.team_id}" ${r.assigned_team_id === t.team_id ? "selected" : ""}>${escapeHtml(t.team_name)} (${escapeHtml(t.availability_status)})</option>`
    ).join("");

  panel.innerHTML = `
    <div style="font-size:13px;">
      <div class="d-flex justify-content-between align-items-center mb-1">
        <code style="font-size:13px;font-weight:700;">${escapeHtml(r.complaint_id)}</code>
        <div>${priorityBadge(r.priority)} ${statusBadge(r.status)}</div>
      </div>
      <h5 style="margin:4px 0;font-size:15px;font-weight:800;">${escapeHtml(r.road_name || r.title)}</h5>
      <div class="text-muted mb-2" style="font-size:12px;">
        <strong>Citizen:</strong> ${escapeHtml(r.reporter_name || "-")} (${escapeHtml(r.reporter_email || "")})<br/>
        <strong>Address:</strong> ${escapeHtml(r.address)}<br/>
        <strong>Coords:</strong> ${Number(r.latitude).toFixed(5)}, ${Number(r.longitude).toFixed(5)} &bull;
        <strong>Date:</strong> ${escapeHtml((r.created_at || "").slice(0, 10))}
      </div>
      <p style="background:#fff;padding:8px;border:1px solid #E2E8F0;border-radius:6px;margin-bottom:8px;">
        <strong>${escapeHtml(r.issue_type)}:</strong> ${escapeHtml(r.description)}
      </p>
      ${photos ? `<div style="margin-bottom:8px;"><div style="font-size:12px;font-weight:700;color:#0F172A;margin-bottom:5px;">Uploaded Road Damage Photo(s) — Click to Enlarge &amp; Verify:</div><div class="d-flex flex-wrap gap-2">${photos}</div></div>` : "<div class='text-muted mb-2' style='font-size:12px;'>No photographs uploaded.</div>"}

      <div class="form-grid" style="grid-template-columns:1fr 1fr;gap:8px;">
        <div class="form-group">
          <label>Priority</label>
          <select id="inspPriority" class="form-control-gov">
            ${["Low", "Medium", "High", "Emergency"].map((p) => `<option value="${p}" ${r.priority === p ? "selected" : ""}>${p}</option>`).join("")}
          </select>
        </div>
        <div class="form-group">
          <label>Assign Team</label>
          <select id="inspTeam" class="form-control-gov">${teamOptions}</select>
        </div>
      </div>
      <div class="form-group mt-2">
        <label>Admin Remarks / Rejection Reason</label>
        <input type="text" id="inspRemarks" class="form-control-gov" value="${escapeHtml(r.admin_notes)}" placeholder="Enter inspection remarks or reason..." />
      </div>

      <div class="d-flex flex-wrap gap-2 mt-3">
        <button type="button" class="btn-gov btn-gov-success btn-sm" onclick="verifyAndQueueComplaint(${r.report_id})">Verify &amp; Send to Optimization</button>
        <button type="button" class="btn-gov btn-gov-primary btn-sm" onclick="saveComplaintPriorityTeam(${r.report_id})">Save Priority &amp; Team</button>
        <button type="button" class="btn-gov btn-gov-danger btn-sm" onclick="rejectComplaint(${r.report_id})">Reject</button>
        ${r.road_id ? `<a href="quantum_optimization.html" class="btn-gov btn-gov-secondary btn-sm">Optimize Road #${r.road_id}</a>` : ""}
      </div>
    </div>
  `;
}

async function verifyAndQueueComplaint(reportId) {
  try {
    const res = await apiFetch(`/api/admin/reports/${reportId}/verify`, {
      method: "PUT",
      body: JSON.stringify({
        priority: document.getElementById("inspPriority").value,
        assigned_team_id: document.getElementById("inspTeam").value || null,
        admin_remarks: document.getElementById("inspRemarks").value.trim() || "Verified and queued for optimization.",
        convert_to_job: true,
      }),
    });
    showToast(res.message, "success");
    await loadAdminMapAndReports();
    inspectComplaint(reportId);
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function saveComplaintPriorityTeam(reportId) {
  try {
    const res = await apiFetch(`/api/admin/reports/${reportId}/priority`, {
      method: "PUT",
      body: JSON.stringify({
        priority: document.getElementById("inspPriority").value,
        assigned_team_id: document.getElementById("inspTeam").value || null,
        admin_remarks: document.getElementById("inspRemarks").value.trim(),
      }),
    });
    showToast(res.message, "success");
    await loadAdminMapAndReports();
    inspectComplaint(reportId);
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function rejectComplaint(reportId) {
  const reason = document.getElementById("inspRemarks").value.trim() || prompt("Enter rejection reason:");
  if (!reason) {
    showToast("A rejection reason is required.", "error");
    return;
  }
  try {
    const res = await apiFetch(`/api/admin/reports/${reportId}/reject`, {
      method: "PUT",
      body: JSON.stringify({ reason }),
    });
    showToast(res.message, "info");
    await loadAdminMapAndReports();
    inspectComplaint(reportId);
  } catch (err) {
    showToast(err.message, "error");
  }
}

function renderActiveLiveSessions(sessions) {
  const tbody = document.getElementById("activeLiveSessionsBody");
  if (!tbody) return;
  tbody.innerHTML = sessions.length
    ? sessions.map((s) => `
      <tr>
        <td>#${s.session_id}</td>
        <td><strong>${escapeHtml(s.citizen_name || "-")}</strong> (@${escapeHtml(s.citizen_username || "")})</td>
        <td><code>${escapeHtml(s.complaint_id || "General")}</code></td>
        <td><code>${s.latest_latitude != null ? Number(s.latest_latitude).toFixed(5) + ", " + Number(s.latest_longitude).toFixed(5) : "-"}</code></td>
        <td>${escapeHtml((s.last_updated_at || "").replace("T", " ").slice(0, 19))}</td>
        <td>${statusBadge(s.sharing_status)}</td>
        <td>
          ${s.sharing_status === "Active"
            ? `<button type="button" class="btn-gov btn-gov-danger btn-sm" onclick="disableLiveSession(${s.session_id})">Disable Session</button>`
            : `<span class="text-muted" style="font-size:12px;">Ended</span>`}
        </td>
      </tr>`).join("")
    : `<tr><td colspan="7" class="text-muted text-center py-3">No citizen live location sharing sessions recorded.</td></tr>`;
}

async function disableLiveSession(sessionId) {
  const reason = prompt("Reason for disabling citizen live location session:", "Operational check completed");
  if (reason === null) return;
  try {
    await apiFetch(`/api/admin/location/sessions/${sessionId}/disable`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    });
    showToast(`Live location session #${sessionId} disabled (audit logged).`, "info");
    await loadAdminMapAndReports();
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function loadAdminUsersView() {
  try {
    const [usersData, reportsData] = await Promise.all([
      apiFetch("/api/admin/users"),
      apiFetch("/api/admin/reports"),
    ]);

    const s = usersData.summary || {};
    document.getElementById("admTotalUsers").textContent = s.total_users ?? 0;
    document.getElementById("admActiveUsers").textContent = s.active_users ?? 0;
    document.getElementById("admLoggedUsers").textContent = s.logged_in_users ?? 0;
    document.getElementById("admTotalReports").textContent = s.total_reports ?? 0;

    const users = usersData.users || [];
    document.getElementById("adminUsersTableBody").innerHTML = users.length
      ? users.map((u) => `
        <tr>
          <td>#${u.user_id}</td>
          <td><strong>${escapeHtml(u.full_name)}</strong></td>
          <td><code>@${escapeHtml(u.username)}</code></td>
          <td>${escapeHtml(u.email)}<div class="text-muted" style="font-size:12px;">${escapeHtml(u.phone || "-")}</div></td>
          <td>${u.created_at ? escapeHtml(u.created_at.replace("T", " ").slice(0, 16)) : "-"}</td>
          <td>${u.last_login_at ? escapeHtml(u.last_login_at.replace("T", " ").slice(0, 16)) : '<span class="text-muted">Never</span>'}</td>
          <td><strong>${u.report_count}</strong></td>
          <td>${statusBadge(u.is_active ? "Active" : "Disabled")}</td>
          <td>
            <button type="button" class="btn-gov ${u.is_active ? "btn-gov-danger" : "btn-gov-success"} btn-sm" onclick="toggleUserActive(${u.user_id}, ${!u.is_active})">
              ${u.is_active ? "Deactivate" : "Activate"}
            </button>
          </td>
        </tr>`).join("")
      : `<tr><td colspan="9" class="text-muted text-center py-4">No registered citizen users yet.</td></tr>`;

    const reports = reportsData.reports || [];
    document.getElementById("adminUserReportsSummaryBody").innerHTML = reports.length
      ? reports.map((r) => `
        <tr>
          <td><code>${escapeHtml(r.complaint_id)}</code></td>
          <td><strong>${escapeHtml(r.reporter_name || "-")}</strong> (@${escapeHtml(r.reporter_username || "-")})</td>
          <td>${escapeHtml(r.road_name || r.title)}</td>
          <td>${escapeHtml(r.address)}</td>
          <td>${renderReportPhotoThumb(r)}</td>
          <td>${priorityBadge(r.priority)}</td>
          <td>${statusBadge(r.status)}</td>
          <td>${r.created_at ? escapeHtml(r.created_at.replace("T", " ").slice(0, 16)) : "-"}</td>
        </tr>`).join("")
      : `<tr><td colspan="8" class="text-muted text-center py-4">No citizen reports submitted yet.</td></tr>`;
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function toggleUserActive(userId, nextState) {
  try {
    await apiFetch(`/api/admin/users/${userId}`, {
      method: "PUT",
      body: JSON.stringify({ is_active: nextState }),
    });
    showToast(`User #${userId} ${nextState ? "activated" : "deactivated"}.`, "success");
    await loadAdminUsersView();
  } catch (err) {
    showToast(err.message, "error");
  }
}
