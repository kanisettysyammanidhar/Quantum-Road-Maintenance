let currentDbSection = "citizen_reports";
let dbSectionsMeta = [];

document.addEventListener("DOMContentLoaded", async () => {
  const user = await ensureAuthenticated(
    "Admin Database Management",
    "Controlled Record Inspection, Archival, CSV Export, Backup & Restore"
  );
  if (!user) return;

  await loadDbOverview();
  await loadDbRecords();
  await loadBackupsAndAudit();

  document.getElementById("dbSearchInput").addEventListener("input", loadDbRecords);
  document.getElementById("dbIncludeArchived").addEventListener("change", loadDbRecords);

  document.getElementById("exportTableCsvBtn").addEventListener("click", () => {
    window.location.href = `/api/admin/database/export?table=${encodeURIComponent(currentDbSection)}`;
  });

  document.getElementById("createBackupBtn").addEventListener("click", async () => {
    try {
      const res = await apiFetch("/api/admin/database/backup", { method: "POST", body: JSON.stringify({}) });
      showToast(res.message, "success");
      await loadDbOverview();
      await loadBackupsAndAudit();
    } catch (err) {
      showToast(err.message, "error");
    }
  });
});

async function loadDbOverview() {
  try {
    const ov = await apiFetch("/api/admin/database/overview");
    document.getElementById("dbHealthVal").textContent = ov.health;
    document.getElementById("dbSizeVal").textContent = `${(ov.db_size_bytes / 1024).toFixed(1)} KB`;
    document.getElementById("dbAuditCount").textContent = ov.counts.admin_audit_logs ?? 0;
    document.getElementById("dbBackupStatus").textContent = ov.latest_backup
      ? `${ov.latest_backup.backup_status} (${ov.latest_backup.created_at.slice(0, 10)})`
      : "No backup yet";

    dbSectionsMeta = ov.sections || [];
    renderSectionTabs();
  } catch (err) {
    showToast(err.message, "error");
  }
}

function renderSectionTabs() {
  const wrap = document.getElementById("dbSectionTabs");
  wrap.innerHTML = dbSectionsMeta.map((sec) => `
    <button type="button"
      class="btn-gov ${sec.key === currentDbSection ? "btn-gov-primary" : "btn-gov-outline"} btn-sm"
      onclick="selectDbSection('${sec.key}')">
      ${escapeHtml(sec.label)} (${sec.count})
    </button>
  `).join("");
}

async function selectDbSection(key) {
  currentDbSection = key;
  renderSectionTabs();
  await loadDbRecords();
}

async function loadDbRecords() {
  const search = document.getElementById("dbSearchInput").value.trim();
  const incArch = document.getElementById("dbIncludeArchived").checked;
  const qs = new URLSearchParams({
    table: currentDbSection,
    search,
    include_archived: String(incArch),
  });

  try {
    const data = await apiFetch(`/api/admin/database/records?${qs.toString()}`);
    const records = data.records || [];
    const head = document.getElementById("dbTableHead");
    const body = document.getElementById("dbTableBody");

    if (!records.length) {
      head.innerHTML = "";
      body.innerHTML = `<tr><td class="text-muted text-center py-4">No records in this section.</td></tr>`;
      return;
    }

    // Pick compact visible columns (excluding long JSON blobs)
    const allCols = Object.keys(records[0]).filter((k) => !["details_json", "photo_paths", "photo_urls", "explanation"].includes(k));
    const cols = allCols.slice(0, 8);
    const pkCol = cols[0];
    const canArchive = ["users", "citizen_reports", "roads", "maintenance", "schedules"].includes(currentDbSection);

    head.innerHTML = `<tr>${cols.map((c) => `<th>${escapeHtml(c)}</th>`).join("")}${canArchive ? "<th>Admin Control</th>" : ""}</tr>`;
    body.innerHTML = records.map((r) => `
      <tr>
        ${cols.map((c) => `<td style="max-width:220px;overflow:hidden;text-overflow:ellipsis;">${escapeHtml(r[c])}</td>`).join("")}
        ${canArchive ? `
          <td style="white-space:nowrap;">
            <button type="button" class="btn-gov btn-gov-outline btn-sm" onclick="archiveDbRecord('${currentDbSection}', ${r[pkCol]}, ${!Boolean(r.is_archived)})">
              ${r.is_archived ? "Restore" : "Archive"}
            </button>
          </td>` : ""}
      </tr>
    `).join("");
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function archiveDbRecord(tableKey, recordId, archiveFlag) {
  try {
    const res = await apiFetch(`/api/admin/database/records/${tableKey}/${recordId}/archive`, {
      method: "POST",
      body: JSON.stringify({ archive: archiveFlag }),
    });
    showToast(res.message, "success");
    await loadDbOverview();
    await loadDbRecords();
    await loadBackupsAndAudit();
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function loadBackupsAndAudit() {
  try {
    const [bRes, aRes] = await Promise.all([
      apiFetch("/api/admin/database/backups"),
      apiFetch("/api/admin/audit-logs"),
    ]);

    const backups = bRes.backups || [];
    document.getElementById("backupLogsBody").innerHTML = backups.length
      ? backups.map((b) => `
        <tr>
          <td>#${b.backup_id}</td>
          <td>${escapeHtml(b.backup_type)}</td>
          <td><code>${escapeHtml(b.file_name)}</code></td>
          <td>${(b.file_size_bytes / 1024).toFixed(1)} KB</td>
          <td>${escapeHtml((b.created_at || "").replace("T", " ").slice(0, 16))}</td>
          <td style="white-space:nowrap;">
            <a href="/api/admin/database/backups/${b.backup_id}/download" class="btn-gov btn-gov-outline btn-sm">Download</a>
            <button type="button" class="btn-gov btn-gov-danger btn-sm" onclick="restoreFromBackup(${b.backup_id})">Restore</button>
          </td>
        </tr>`).join("")
      : `<tr><td colspan="6" class="text-muted">No backups created yet.</td></tr>`;

    const logs = aRes.logs || [];
    document.getElementById("adminAuditLogsBody").innerHTML = logs.length
      ? logs.map((l) => `
        <tr>
          <td><code>${escapeHtml(l.action)}</code></td>
          <td>${escapeHtml(l.affected_table)}</td>
          <td style="font-size:12px;">${escapeHtml(l.description)}</td>
          <td style="font-size:11.5px;white-space:nowrap;">${escapeHtml((l.timestamp || "").replace("T", " ").slice(0, 19))}</td>
        </tr>`).join("")
      : `<tr><td colspan="4" class="text-muted">No administrative audit entries yet.</td></tr>`;
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function restoreFromBackup(backupId) {
  if (!confirm(`Are you sure you want to restore the database from Backup #${backupId}? A pre-restore safety backup will be created first.`)) {
    return;
  }
  const pwd = prompt("Re-enter Administrator password to confirm restore:");
  if (!pwd) return;

  try {
    const res = await apiFetch("/api/admin/database/restore", {
      method: "POST",
      body: JSON.stringify({ backup_id: backupId, confirmed: true, admin_password: pwd }),
    });
    showToast(res.message, "success");
    await loadDbOverview();
    await loadDbRecords();
    await loadBackupsAndAudit();
  } catch (err) {
    showToast(err.message, "error");
  }
}
