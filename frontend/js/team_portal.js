let teamMapCtrl = null;

document.addEventListener("DOMContentLoaded", async () => {
  if (window.lucide) window.lucide.createIcons();

  try {
    const sess = await apiFetch("/api/team/session");
    if (!sess.authenticated) {
      window.location.href = "team_login.html";
      return;
    }
    if (sess.csrf_token) cachedCsrfToken = sess.csrf_token;
    document.getElementById("teamNameBadge").textContent = sess.team.team_name;
  } catch {
    window.location.href = "team_login.html";
    return;
  }

  teamMapCtrl = initLiveMap("teamJobsMap", { zoom: 12 });
  document.getElementById("teamLogoutBtn").addEventListener("click", async () => {
    await apiFetch("/api/team/logout", { method: "POST" });
    window.location.href = "team_login.html";
  });

  await loadTeamJobs();
});

async function loadTeamJobs() {
  try {
    const data = await apiFetch("/api/maintenance/jobs");
    const cJobs = data.complaint_jobs || [];
    const sJobs = data.scheduled_jobs || [];
    const notifs = data.notifications || [];

    // Render assigned job markers on the map
    if (teamMapCtrl) {
      const roadPins = sJobs
        .filter((s) => s.latitude && s.longitude)
        .map((s) => ({
          road_id: s.road_id,
          road_name: s.road_name,
          location: s.location || "",
          area: "",
          road_condition: s.road_condition || "Poor",
          traffic_level: s.traffic_level || "Medium",
          maintenance_status: s.schedule_status,
          latitude: s.latitude,
          longitude: s.longitude,
        }));
      teamMapCtrl.renderData(roadPins, cJobs);
    }

    document.getElementById("teamNotifsBox").innerHTML = notifs.length
      ? notifs.map((n) => `
        <div class="gov-alert gov-alert-info">
          <div>
            <strong>${escapeHtml(n.title)}</strong>
            <div style="font-size:12.5px;">${escapeHtml(n.message)}</div>
            <div class="text-muted" style="font-size:11px;">${escapeHtml((n.created_at || "").replace("T", " ").slice(0, 19))}</div>
          </div>
        </div>`).join("")
      : `<p class="text-muted">No new crew assignment notifications.</p>`;

    document.getElementById("teamComplaintJobsBody").innerHTML = cJobs.length
      ? cJobs.map((j) => `
        <tr>
          <td><code>${escapeHtml(j.complaint_id)}</code></td>
          <td><strong>${escapeHtml(j.road_name || j.title)}</strong><div class="text-muted" style="font-size:12px;">${escapeHtml(j.address)}</div></td>
          <td>${priorityBadge(j.priority)}</td>
          <td>${statusBadge(j.status)}</td>
          <td style="min-width:190px;">
            <a href="${escapeHtml(j.directions_url)}" target="_blank" class="btn-gov btn-gov-outline btn-sm mb-1">Get Directions</a>
            <div class="d-flex gap-1 flex-wrap mt-1">
              <button type="button" class="btn-gov btn-gov-secondary btn-sm" onclick="updateTeamJob(${j.report_id}, 'In Progress')">Start</button>
              <button type="button" class="btn-gov btn-gov-success btn-sm" onclick="updateTeamJob(${j.report_id}, 'Completed')">Complete</button>
            </div>
          </td>
          <td style="min-width:230px;">
            <form onsubmit="submitProof(event, ${j.report_id})">
              <input type="file" id="proofFile_${j.report_id}" class="form-control-gov mb-1" accept=".jpg,.jpeg,.png,.webp" style="padding:4px;min-height:32px;font-size:12px;" required />
              <input type="text" id="proofRemarks_${j.report_id}" class="form-control-gov mb-1" placeholder="Completion remarks" style="min-height:32px;font-size:12px;" />
              <button type="submit" class="btn-gov btn-gov-primary btn-sm w-100">Upload Proof</button>
            </form>
          </td>
        </tr>`).join("")
      : `<tr><td colspan="6" class="text-muted text-center py-3">No complaint repair jobs assigned to your team yet.</td></tr>`;

    document.getElementById("teamScheduleJobsBody").innerHTML = sJobs.length
      ? sJobs.map((s) => `
        <tr>
          <td><strong>${escapeHtml(s.road_name)}</strong><div class="text-muted" style="font-size:12px;">${escapeHtml(s.location || "")}</div></td>
          <td>${escapeHtml(s.maintenance_date)}<div class="text-muted" style="font-size:12px;">${escapeHtml(s.start_time)}-${escapeHtml(s.end_time)}</div></td>
          <td>${priorityBadge(s.priority || "Medium")}</td>
          <td>${statusBadge(s.schedule_status)}</td>
          <td style="white-space:nowrap;">
            ${s.directions_url ? `<a href="${escapeHtml(s.directions_url)}" target="_blank" class="btn-gov btn-gov-outline btn-sm">Directions</a>` : ""}
            <button type="button" class="btn-gov btn-gov-secondary btn-sm" onclick="updateSchedJob(${s.schedule_id}, 'In Progress')">In Progress</button>
            <button type="button" class="btn-gov btn-gov-success btn-sm" onclick="updateSchedJob(${s.schedule_id}, 'Completed')">Complete</button>
          </td>
        </tr>`).join("")
      : `<tr><td colspan="5" class="text-muted text-center py-3">No scheduled roadwork assigned to your team.</td></tr>`;
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function updateTeamJob(reportId, status) {
  try {
    await apiFetch(`/api/maintenance/jobs/${reportId}/status`, {
      method: "PUT",
      body: JSON.stringify({ status }),
    });
    showToast(`Job updated to ${status}.`, "success");
    await loadTeamJobs();
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function submitProof(e, reportId) {
  e.preventDefault();
  const fileEl = document.getElementById(`proofFile_${reportId}`);
  const remEl = document.getElementById(`proofRemarks_${reportId}`);
  if (!fileEl.files.length) return;

  const fd = new FormData();
  fd.append("photo", fileEl.files[0]);
  fd.append("completion_remarks", remEl.value.trim() || "Repair completed and verified on site.");
  fd.append("mark_completed", "true");

  try {
    await apiFetch(`/api/maintenance/jobs/${reportId}/proof`, { method: "POST", body: fd });
    showToast("Completion photograph uploaded and job marked Completed!", "success");
    await loadTeamJobs();
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function updateSchedJob(scheduleId, status) {
  try {
    await apiFetch(`/api/maintenance/schedules/${scheduleId}/status`, {
      method: "PUT",
      body: JSON.stringify({ status }),
    });
    showToast(`Schedule updated to ${status}.`, "success");
    await loadTeamJobs();
  } catch (err) {
    showToast(err.message, "error");
  }
}
