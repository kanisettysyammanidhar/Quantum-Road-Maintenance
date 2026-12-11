let trafficChartInstance = null;

document.addEventListener("DOMContentLoaded", async () => {
  const user = await ensureAuthenticated(
    "Traffic Analysis",
    "Simulated Congestion Assessment, Off-Peak Suitability & Detour Planning"
  );
  if (!user) return;

  await loadRoadsDropdown();
  await loadTrafficData();

  document.getElementById("trafficForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch("/api/traffic", {
        method: "POST",
        body: JSON.stringify({
          road_id: Number(document.getElementById("tRoadId").value),
          traffic_level: document.getElementById("tLevel").value,
          estimated_disruption: Number(document.getElementById("tDisruption").value),
          time_period: document.getElementById("tPeriod").value,
          alternative_route: document.getElementById("tAltRoute").value.trim(),
        }),
      });
      showToast("Traffic observation updated.", "success");
      await loadTrafficData();
    } catch (err) {
      showToast(err.message, "error");
    }
  });
});

async function loadRoadsDropdown() {
  const res = await apiFetch("/api/roads");
  const sel = document.getElementById("tRoadId");
  sel.innerHTML = (res.roads || []).map(
    (r) => `<option value="${r.road_id}">#${r.road_id} ${escapeHtml(r.road_name)}</option>`
  ).join("");
}

async function loadTrafficData() {
  try {
    const data = await apiFetch("/api/traffic");
    const items = data.traffic || [];
    const summary = data.summary || {};

    document.getElementById("tTotal").textContent = summary.total_records ?? 0;
    document.getElementById("tHeavy").textContent = summary.heavy_traffic_count ?? 0;
    document.getElementById("tOffPeak").textContent = summary.off_peak_recommended_count ?? 0;
    document.getElementById("tAvg").textContent = summary.average_disruption ?? 0;

    const tbody = document.getElementById("trafficTableBody");
    tbody.innerHTML = items.map((t) => {
      const offPeakRec = t.traffic_level === "High" || t.estimated_disruption >= 60
        ? '<span class="status-badge badge-teal">Night Off-Peak (22:00-04:00)</span>'
        : '<span class="status-badge badge-neutral">Flexible / Mid-Day</span>';
      return `
        <tr>
          <td><strong>${escapeHtml(t.road_name)}</strong> ${t.emergency_route ? '<span class="status-badge badge-danger">Emergency Route</span>' : ""}</td>
          <td>${escapeHtml(t.area || "-")}</td>
          <td>${trafficBadge(t.traffic_level)}</td>
          <td><strong>${Number(t.estimated_disruption).toFixed(1)}</strong> / 100</td>
          <td>${escapeHtml(t.time_period)}</td>
          <td>${offPeakRec}</td>
          <td>${escapeHtml(t.alternative_route)}</td>
          <td><span class="status-badge badge-warning">${escapeHtml(t.data_source)}</span></td>
        </tr>`;
    }).join("");

    const ctx = document.getElementById("trafficDisruptionChart");
    if (trafficChartInstance) trafficChartInstance.destroy();
    trafficChartInstance = new Chart(ctx, {
      type: "bar",
      data: {
        labels: items.map((t) => t.road_name),
        datasets: [{
          label: "Estimated Disruption Index",
          data: items.map((t) => t.estimated_disruption),
          backgroundColor: items.map((t) =>
            t.traffic_level === "High" ? "#DC2626" : t.traffic_level === "Medium" ? "#F59E0B" : "#16A34A"
          ),
          borderRadius: 5,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: { y: { beginAtZero: true, max: 100 } },
      },
    });
  } catch (err) {
    showToast(err.message, "error");
  }
}
