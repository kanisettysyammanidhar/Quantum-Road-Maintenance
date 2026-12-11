document.addEventListener("DOMContentLoaded", async () => {
  const user = await ensureAuthenticated(
    "Maintenance Teams",
    "Admin-Only Crew Account Creation, Password Control & Availability"
  );
  if (!user) return;

  await loadTeams();

  const teamNameInput = document.getElementById("teamName");
  const teamUserInput = document.getElementById("teamUsername");
  teamNameInput.addEventListener("input", () => {
    if (!teamUserInput.dataset.manualEdit) {
      teamUserInput.value = teamNameInput.value
        .trim()
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "_")
        .replace(/^_+|_+$/g, "");
    }
  });
  teamUserInput.addEventListener("input", () => {
    teamUserInput.dataset.manualEdit = teamUserInput.value.trim() ? "1" : "";
  });

  document.getElementById("teamForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch("/api/teams", {
        method: "POST",
        body: JSON.stringify({
          team_name: document.getElementById("teamName").value.trim(),
          username: document.getElementById("teamUsername").value.trim().toLowerCase(),
          password: document.getElementById("teamPassword").value,
          email: document.getElementById("teamEmail").value.trim(),
          phone: document.getElementById("teamPhone").value.trim(),
          specialization: document.getElementById("teamSpec").value.trim() || "General Road Maintenance",
          availability_status: document.getElementById("teamAvail").value,
        }),
      });
      showToast("Maintenance team and login password created.", "success");
      document.getElementById("teamForm").reset();
      delete teamUserInput.dataset.manualEdit;
      await loadTeams();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  const modal = document.getElementById("teamPassModal");
  document.getElementById("closeTeamPassModalBtn").addEventListener("click", () => {
    modal.style.display = "none";
  });
  modal.addEventListener("click", (ev) => {
    if (ev.target === modal) modal.style.display = "none";
  });
  document.getElementById("teamPassResetForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const tid = document.getElementById("resetPassTeamId").value;
    const newPassword = document.getElementById("resetPassNewInput").value;
    try {
      const res = await apiFetch(`/api/teams/${tid}/password`, {
        method: "PUT",
        body: JSON.stringify({ new_password: newPassword }),
      });
      showToast(res.message || "Team password updated.", "success");
      document.getElementById("teamPassResetForm").reset();
      modal.style.display = "none";
    } catch (err) {
      showToast(err.message, "error");
    }
  });
});

async function loadTeams() {
  try {
    const data = await apiFetch("/api/teams");
    const teams = data.teams || [];
    const tbody = document.getElementById("teamsTableBody");
    tbody.innerHTML = teams.map((t) => `
      <tr>
        <td>#${t.team_id}</td>
        <td><strong>${escapeHtml(t.team_name)}</strong></td>
        <td><code>${escapeHtml(t.username || "-")}</code></td>
        <td>
          <div style="font-size:12px;">${escapeHtml(t.email || "-")}</div>
          <div class="text-muted" style="font-size:11.5px;">${escapeHtml(t.phone || "")}</div>
        </td>
        <td>${escapeHtml(t.specialization)}</td>
        <td>${statusBadge(t.availability_status)}</td>
        <td>
          <select class="form-control-gov" style="width:auto;padding:4px 8px;font-size:12px;" onchange="changeAvailability(${t.team_id}, this.value)">
            ${["Available", "Busy", "On Leave"].map(
              (st) => `<option value="${st}" ${t.availability_status === st ? "selected" : ""}>${st}</option>`
            ).join("")}
          </select>
        </td>
        <td style="white-space:nowrap;">
          <button type="button" class="btn-gov btn-gov-secondary btn-sm" onclick="openTeamPasswordModal(${t.team_id}, '${escapeHtml(t.team_name)}', '${escapeHtml(t.username || "")}')">Set Password</button>
          <button type="button" class="btn-gov btn-gov-danger btn-sm" onclick="removeTeam(${t.team_id}, '${escapeHtml(t.team_name)}')">Delete</button>
        </td>
      </tr>
    `).join("");
  } catch (err) {
    showToast(err.message, "error");
  }
}

function openTeamPasswordModal(teamId, teamName, username) {
  document.getElementById("resetPassTeamId").value = teamId;
  document.getElementById("resetPassNewInput").value = "";
  document.getElementById("teamPassModalLabel").textContent =
    `Assign new login password for ${teamName}${username ? ` (@${username})` : ""}:`;
  document.getElementById("teamPassModal").style.display = "flex";
}

async function changeAvailability(teamId, status) {
  try {
    await apiFetch(`/api/teams/${teamId}`, {
      method: "PUT",
      body: JSON.stringify({ availability_status: status }),
    });
    showToast("Team availability updated.", "success");
    await loadTeams();
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function removeTeam(teamId, name) {
  if (!confirm(`Delete team "${name}"?`)) return;
  try {
    await apiFetch(`/api/teams/${teamId}`, { method: "DELETE" });
    showToast(`Deleted ${name}.`, "success");
    await loadTeams();
  } catch (err) {
    showToast(err.message, "error");
  }
}
