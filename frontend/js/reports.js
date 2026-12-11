document.addEventListener("DOMContentLoaded", async () => {
  const user = await ensureAuthenticated(
    "Reports & Notifications",
    "Export Official CSV / PDF Reports & Monitor Operational Warnings"
  );
  if (!user) return;

  await loadReportPreview();

  document.getElementById("reportTypeSelect").addEventListener("change", loadReportPreview);
  document.getElementById("previewReportBtn").addEventListener("click", loadReportPreview);

  document.getElementById("exportCsvBtn").addEventListener("click", () => {
    const type = document.getElementById("reportTypeSelect").value;
    window.location.href = `/api/reports/export/csv?type=${encodeURIComponent(type)}`;
  });

  document.getElementById("exportPdfBtn").addEventListener("click", () => {
    const type = document.getElementById("reportTypeSelect").value;
    window.location.href = `/api/reports/export/pdf?type=${encodeURIComponent(type)}`;
  });
});

async function loadReportPreview() {
  const type = document.getElementById("reportTypeSelect").value;
  try {
    const data = await apiFetch(`/api/reports?type=${encodeURIComponent(type)}`);
    document.getElementById("reportPreviewTitle").textContent = data.title;
    document.getElementById("reportHead").innerHTML = `<tr>${(data.headers || []).map((h) => `<th>${escapeHtml(h)}</th>`).join("")}</tr>`;
    const rows = data.rows || [];
    document.getElementById("reportBody").innerHTML = rows.length
      ? rows.map((row) => `<tr>${row.map((cell) => `<td>${escapeHtml(cell)}</td>`).join("")}</tr>`).join("")
      : `<tr><td colspan="${(data.headers || []).length || 1}" class="text-muted text-center py-4">No records available for this report.</td></tr>`;

    renderNotifications(data.notifications || []);
  } catch (err) {
    showToast(err.message, "error");
  }
}

function renderNotifications(items) {
  const box = document.getElementById("notificationsContainer");
  if (!items.length) {
    box.innerHTML = `<p class="text-muted mb-0">No active alerts or warnings.</p>`;
    return;
  }
  const clsMap = {
    danger: "gov-alert-danger",
    warning: "gov-alert-warning",
    success: "gov-alert-success",
    info: "gov-alert-info",
  };
  box.innerHTML = items.map((n) => `
    <div class="gov-alert ${clsMap[n.type] || "gov-alert-info"}">
      <div>
        <strong>[${escapeHtml(n.category)}] ${escapeHtml(n.title)}:</strong>
        ${escapeHtml(n.message)}
      </div>
    </div>
  `).join("");
}
