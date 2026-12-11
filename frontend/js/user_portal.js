let portalMapCtrl = null;
let overviewMapCtrl = null;
let myReportsCache = [];
let allRoadsCache = [];
let communityPinsCache = [];
let liveWatchId = null;
let activeLiveSessionId = null;

document.addEventListener("DOMContentLoaded", async () => {
  if (window.lucide) window.lucide.createIcons();

  // Check citizen session
  try {
    const sess = await apiFetch("/api/citizen/session");
    if (!sess.authenticated) {
      window.location.href = "user_login.html";
      return;
    }
    if (sess.csrf_token) cachedCsrfToken = sess.csrf_token;
    document.getElementById("portalUserName").textContent = sess.user.full_name || sess.user.username;
  } catch {
    window.location.href = "user_login.html";
    return;
  }

  initCitizenNavigation();
  initReportMapAndForm();
  initLiveSharingControls();
  initSecurityTab();

  document.getElementById("userLogoutBtn").addEventListener("click", doCitizenLogout);
  document.getElementById("sidebarLogoutBtn").addEventListener("click", doCitizenLogout);

  await refreshCitizenPortal();
  await checkExistingLiveSession();
});

async function doCitizenLogout() {
  stopBrowserGeolocationWatch();
  try {
    await apiFetch("/api/location/share/stop", { method: "POST", body: JSON.stringify({}) });
  } catch {
    // Ignore if no active sharing session
  }
  await apiFetch("/api/citizen/logout", { method: "POST" });
  window.location.href = "user_login.html";
}

function initCitizenNavigation() {
  const sidebar = document.getElementById("citizenSidebar");
  const backdrop = document.getElementById("citizenBackdrop");
  const menuBtn = document.getElementById("citizenMenuBtn");

  if (menuBtn) {
    menuBtn.addEventListener("click", () => {
      sidebar.classList.toggle("open");
      backdrop.classList.toggle("show");
    });
  }
  if (backdrop) {
    backdrop.addEventListener("click", () => {
      sidebar.classList.remove("open");
      backdrop.classList.remove("show");
    });
  }

  function showSection(secId) {
    document.querySelectorAll(".citizen-section").forEach((s) => s.classList.add("d-none"));
    const target = document.getElementById(secId);
    if (target) target.classList.remove("d-none");

    document.querySelectorAll(".citizen-nav-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.section === secId);
    });

    sidebar.classList.remove("open");
    backdrop.classList.remove("show");

    if (secId === "secReport" && portalMapCtrl) {
      setTimeout(() => portalMapCtrl.map.invalidateSize(), 120);
    }
    if (secId === "secMapView") {
      if (!overviewMapCtrl) {
        overviewMapCtrl = initLiveMap("citizenOverviewMap", { zoom: 12 });
      }
      if (overviewMapCtrl) {
        setTimeout(() => {
          overviewMapCtrl.map.invalidateSize();
          overviewMapCtrl.renderData(allRoadsCache, communityPinsCache);
        }, 120);
      }
    }
  }

  window.showCitizenSection = showSection;

  document.querySelectorAll(".citizen-nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => showSection(btn.dataset.section));
  });
  document.querySelectorAll(".jump-section-btn").forEach((btn) => {
    btn.addEventListener("click", () => showSection(btn.dataset.target));
  });
}

function initReportMapAndForm() {
  portalMapCtrl = initLiveMap("userPortalMap", { zoom: 12, fitBounds: false });

  async function applyPickedCoords(lat, lng, customLabel = null) {
    document.getElementById("repLat").value = Number(lat).toFixed(5);
    document.getElementById("repLng").value = Number(lng).toFixed(5);
    if (portalMapCtrl) {
      portalMapCtrl.setPickerPin(lat, lng, customLabel || "Damaged Road Pin", true, (dLat, dLng) => {
        applyPickedCoords(dLat, dLng, "Adjusted Road Pin");
      });
    }
    const rev = await reverseGeocodeCoords(lat, lng);
    if (rev) {
      if (rev.address) document.getElementById("repAddress").value = rev.address;
      if (rev.road_name && !document.getElementById("repRoadName").value.trim()) {
        document.getElementById("repRoadName").value = rev.road_name;
      }
      if (rev.area) document.getElementById("repArea").value = rev.area;
      if (rev.district) document.getElementById("repDistrict").value = rev.district;
      if (rev.state) document.getElementById("repState").value = rev.state;
    }
  }

  if (portalMapCtrl) {
    portalMapCtrl.map.on("click", (e) => {
      applyPickedCoords(e.latlng.lat, e.latlng.lng, "Selected Complaint Location");
    });
  }

  // Prominent Map Search Box with Multi-Candidate Selection
  const searchInput = document.getElementById("mapSearchInput");
  const searchBtn = document.getElementById("mapSearchBtn");
  const candidatesBox = document.getElementById("searchCandidatesBox");

  async function performMapSearch() {
    const q = searchInput.value.trim();
    if (q.length < 2) {
      showToast("Enter a road name, area, village, landmark, or PIN code.", "error");
      return;
    }
    candidatesBox.classList.remove("d-none");
    candidatesBox.innerHTML = `<div class="p-2 text-muted" style="font-size:12.5px;">Searching locations...</div>`;
    const candidates = await searchLocationCandidates(q);
    if (!candidates.length) {
      candidatesBox.innerHTML = `<div class="p-2 text-muted" style="font-size:12.5px;">No exact location matched. Please click or drag the marker directly on the map.</div>`;
      return;
    }
    if (candidates.length === 1) {
      candidatesBox.classList.add("d-none");
      const c = candidates[0];
      document.getElementById("repAddress").value = c.label;
      if (c.area) document.getElementById("repArea").value = c.area;
      if (c.district) document.getElementById("repDistrict").value = c.district;
      if (c.state) document.getElementById("repState").value = c.state;
      await applyPickedCoords(c.latitude, c.longitude, c.label);
      return;
    }

    // Multiple matches: let citizen choose explicitly
    candidatesBox.innerHTML = `<div class="px-2 py-1 fw-bold" style="font-size:11.5px;background:#EFF6FF;color:#1D4ED8;">Select the exact matching location:</div>` +
      candidates.map((c, idx) => `
        <button type="button" class="search-candidate-item" data-idx="${idx}">
          <strong>${escapeHtml(c.label)}</strong>
          <div class="text-muted" style="font-size:11px;">${escapeHtml(c.source)} &bull; ${Number(c.latitude).toFixed(4)}, ${Number(c.longitude).toFixed(4)}</div>
        </button>
      `).join("");

    candidatesBox.querySelectorAll(".search-candidate-item").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const chosen = candidates[Number(btn.dataset.idx)];
        candidatesBox.classList.add("d-none");
        document.getElementById("repAddress").value = chosen.label;
        if (chosen.area) document.getElementById("repArea").value = chosen.area;
        if (chosen.district) document.getElementById("repDistrict").value = chosen.district;
        if (chosen.state) document.getElementById("repState").value = chosen.state;
        await applyPickedCoords(chosen.latitude, chosen.longitude, chosen.label);
      });
    });
  }

  searchBtn.addEventListener("click", performMapSearch);
  searchInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      performMapSearch();
    }
  });

  // Use My Current Location button (never requested automatically)
  const gpsBtn = document.getElementById("useCurrentGpsBtn");
  const gpsBanner = document.getElementById("gpsStatusBanner");
  gpsBtn.addEventListener("click", () => {
    gpsBanner.classList.remove("d-none");
    if (!navigator.geolocation) {
      gpsBanner.className = "gov-alert gov-alert-warning";
      gpsBanner.textContent = "Your browser does not support GPS geolocation. Please search or click on the map to select the location manually.";
      return;
    }
    gpsBanner.className = "gov-alert gov-alert-info";
    gpsBanner.textContent = "Requesting device GPS permission...";
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        const { latitude, longitude, accuracy } = pos.coords;
        gpsBanner.className = "gov-alert gov-alert-success";
        gpsBanner.textContent = `GPS detected (${latitude.toFixed(5)}, ${longitude.toFixed(5)}, accuracy ~${Math.round(accuracy)}m). You may drag the marker if needed.`;
        await applyPickedCoords(latitude, longitude, "Current GPS Location");
      },
      (err) => {
        gpsBanner.className = "gov-alert gov-alert-warning";
        gpsBanner.textContent = `GPS permission denied or unavailable (${err.message}). You can still select the road location using the Search box or clicking on the map.`;
      },
      { enableHighAccuracy: true, timeout: 10000 }
    );
  });

  // Manual Lat/Lng sync
  function syncCoords() {
    const lat = parseFloat(document.getElementById("repLat").value);
    const lng = parseFloat(document.getElementById("repLng").value);
    if (!Number.isNaN(lat) && !Number.isNaN(lng) && portalMapCtrl) {
      portalMapCtrl.setPickerPin(lat, lng, "Manual Coordinates", true, (dLat, dLng) => {
        applyPickedCoords(dLat, dLng, "Adjusted Road Pin");
      });
    }
  }
  document.getElementById("repLat").addEventListener("change", syncCoords);
  document.getElementById("repLng").addEventListener("change", syncCoords);

  // Multi-photo validation & preview before submit
  const photoInput = document.getElementById("repPhotos");
  const previewGrid = document.getElementById("photoPreviewGrid");
  photoInput.addEventListener("change", () => {
    previewGrid.innerHTML = "";
    const files = Array.from(photoInput.files || []);
    if (files.length > 5) {
      showToast("Maximum 5 photographs allowed per complaint.", "error");
      photoInput.value = "";
      return;
    }
    for (const f of files) {
      if (!["image/jpeg", "image/png", "image/webp"].includes(f.type)) {
        showToast(`Unsupported image type: ${f.name}. Use JPG, PNG, or WebP.`, "error");
        photoInput.value = "";
        previewGrid.innerHTML = "";
        return;
      }
      if (f.size > 5 * 1024 * 1024) {
        showToast(`${f.name} exceeds 5MB limit.`, "error");
        photoInput.value = "";
        previewGrid.innerHTML = "";
        return;
      }
      const reader = new FileReader();
      reader.onload = (ev) => {
        const card = document.createElement("div");
        card.className = "photo-thumb-card";
        card.innerHTML = `<img src="${ev.target.result}" alt="Preview" /><div style="font-size:10px;padding:3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${escapeHtml(f.name)}</div>`;
        previewGrid.appendChild(card);
      };
      reader.readAsDataURL(f);
    }
  });

  // Submit complaint using multipart/form-data
  document.getElementById("citizenReportForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errBox = document.getElementById("reportFormError");
    errBox.classList.add("d-none");

    if (!photoInput.files || photoInput.files.length === 0) {
      errBox.textContent = "Please capture or upload at least one photograph of the damaged road.";
      errBox.classList.remove("d-none");
      showToast("Road photograph is required.", "error");
      return;
    }

    const btn = document.getElementById("submitReportBtn");
    const orig = btn.innerHTML;
    btn.disabled = true;
    btn.textContent = "Submitting Complaint...";

    try {
      const fd = new FormData();
      fd.append("road_name", document.getElementById("repRoadName").value.trim());
      fd.append("area", document.getElementById("repArea").value.trim());
      fd.append("district", document.getElementById("repDistrict").value.trim());
      fd.append("state", document.getElementById("repState").value.trim());
      fd.append("address", document.getElementById("repAddress").value.trim());
      fd.append("location_name", document.getElementById("repAddress").value.trim());
      fd.append("problem_type", document.getElementById("repType").value);
      fd.append("severity", document.getElementById("repSeverity").value);
      fd.append("latitude", document.getElementById("repLat").value);
      fd.append("longitude", document.getElementById("repLng").value);
      fd.append("description", document.getElementById("repDesc").value.trim());
      fd.append("remarks", document.getElementById("repRemarks").value.trim());
      for (const f of photoInput.files || []) {
        fd.append("photos", f);
      }

      const res = await apiFetch("/api/citizen/reports", { method: "POST", body: fd });
      showToast(res.message || "Complaint submitted!", "success");
      document.getElementById("citizenReportForm").reset();
      previewGrid.innerHTML = "";
      document.getElementById("repArea").value = "Zone A";
      document.getElementById("repDistrict").value = "Bengaluru Urban";
      document.getElementById("repState").value = "Karnataka";
      document.getElementById("repLat").value = "12.97160";
      document.getElementById("repLng").value = "77.59460";
      await refreshCitizenPortal();
      window.showCitizenSection("secMyReports");
    } catch (err) {
      errBox.textContent = err.message;
      errBox.classList.remove("d-none");
    } finally {
      btn.disabled = false;
      btn.innerHTML = orig;
      if (window.lucide) window.lucide.createIcons();
    }
  });
}

function initLiveSharingControls() {
  const startBtn = document.getElementById("startLiveShareBtn");
  const stopBtn = document.getElementById("stopLiveShareBtn");

  startBtn.addEventListener("click", () => {
    if (!document.getElementById("liveShareConsentChk").checked) {
      showToast("Please check the explicit consent box before sharing your live location.", "error");
      return;
    }
    if (!navigator.geolocation) {
      showToast("Geolocation is not supported in this browser.", "error");
      return;
    }

    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        try {
          const { latitude, longitude, accuracy } = pos.coords;
          await apiFetch("/api/location/consent", { method: "POST", body: JSON.stringify({ consent_status: true }) });
          const res = await apiFetch("/api/location/share/start", {
            method: "POST",
            body: JSON.stringify({
              consent_status: true,
              latitude,
              longitude,
              accuracy,
              report_id: document.getElementById("liveShareReportSelect").value || null,
            }),
          });
          activeLiveSessionId = res.session.session_id;
          renderLiveSharingUI(res.session);
          startBrowserGeolocationWatch();
          showToast("Live location sharing started.", "success");
        } catch (err) {
          showToast(err.message, "error");
        }
      },
      (err) => {
        showToast(`Could not obtain GPS permission (${err.message}).`, "error");
      },
      { enableHighAccuracy: true, timeout: 10000 }
    );
  });

  stopBtn.addEventListener("click", async () => {
    stopBrowserGeolocationWatch();
    try {
      await apiFetch("/api/location/share/stop", {
        method: "POST",
        body: JSON.stringify({ session_id: activeLiveSessionId }),
      });
      activeLiveSessionId = null;
      renderLiveSharingUI(null);
      showToast("Live location sharing stopped.", "info");
    } catch (err) {
      showToast(err.message, "error");
    }
  });
}

function startBrowserGeolocationWatch() {
  stopBrowserGeolocationWatch();
  if (!navigator.geolocation) return;
  liveWatchId = navigator.geolocation.watchPosition(
    async (pos) => {
      if (!activeLiveSessionId) return;
      try {
        const res = await apiFetch("/api/location/share/update", {
          method: "POST",
          body: JSON.stringify({
            session_id: activeLiveSessionId,
            latitude: pos.coords.latitude,
            longitude: pos.coords.longitude,
            accuracy: pos.coords.accuracy,
          }),
        });
        renderLiveSharingUI(res.session);
      } catch (err) {
        // Stop automatically if session was expired or disabled by admin
        stopBrowserGeolocationWatch();
        activeLiveSessionId = null;
        renderLiveSharingUI(null, err.message);
      }
    },
    () => {},
    { enableHighAccuracy: true, maximumAge: 10000 }
  );
}

function stopBrowserGeolocationWatch() {
  if (liveWatchId !== null && navigator.geolocation) {
    navigator.geolocation.clearWatch(liveWatchId);
    liveWatchId = null;
  }
}

async function checkExistingLiveSession() {
  try {
    const res = await apiFetch("/api/location/share/status");
    const sess = res.session;
    if (sess && sess.sharing_status === "Active") {
      activeLiveSessionId = sess.session_id;
      renderLiveSharingUI(sess);
      startBrowserGeolocationWatch();
    } else if (sess && sess.sharing_status === "Disabled by Admin") {
      renderLiveSharingUI(sess);
    }
  } catch {
    // Ignore
  }
}

function renderLiveSharingUI(sess, noticeMsg = "") {
  const badge = document.getElementById("liveSharingBadge");
  const chip = document.getElementById("liveShareStatusChip");
  const startBtn = document.getElementById("startLiveShareBtn");
  const stopBtn = document.getElementById("stopLiveShareBtn");
  const meta = document.getElementById("liveShareMetaText");

  if (sess && sess.sharing_status === "Active") {
    badge.classList.remove("d-none");
    chip.className = "status-badge badge-success";
    chip.textContent = "Sharing Active";
    startBtn.classList.add("d-none");
    stopBtn.classList.remove("d-none");
    meta.textContent = `Session #${sess.session_id} | Latest GPS: ${Number(sess.latest_latitude).toFixed(5)}, ${Number(sess.latest_longitude).toFixed(5)} | Last Updated: ${(sess.last_updated_at || "").replace("T", " ").slice(0, 19)}`;
  } else {
    badge.classList.add("d-none");
    chip.className = sess && sess.sharing_status === "Disabled by Admin" ? "status-badge badge-danger" : "status-badge badge-neutral";
    chip.textContent = sess ? sess.sharing_status : "Not Sharing";
    startBtn.classList.remove("d-none");
    stopBtn.classList.add("d-none");
    meta.textContent = noticeMsg || (sess && sess.disabled_reason ? `Admin Notice: ${sess.disabled_reason}` : "Live location sharing is currently inactive.");
  }
}

function initSecurityTab() {
  document.getElementById("citizenSecPassForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch("/api/citizen/change-password", {
        method: "POST",
        body: JSON.stringify({
          current_password: document.getElementById("cCurPass").value,
          new_password: document.getElementById("cNewPass").value,
        }),
      });
      document.getElementById("citizenSecPassForm").reset();
      showToast("Password updated successfully.", "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  });
}

async function refreshCitizenPortal() {
  try {
    const [dashData, mapData] = await Promise.all([
      apiFetch("/api/citizen/dashboard"),
      apiFetch("/api/citizen/map-data"),
    ]);

    const s = dashData.stats || {};
    document.getElementById("cStatTotal").textContent = s.total_reports ?? 0;
    document.getElementById("cStatPending").textContent = s.pending_reports ?? 0;
    document.getElementById("cStatReview").textContent = s.under_review ?? 0;
    document.getElementById("cStatVerified").textContent = s.verified_reports ?? 0;
    document.getElementById("cStatScheduled").textContent = s.scheduled_repairs ?? 0;
    document.getElementById("cStatCompleted").textContent = s.completed_reports ?? 0;

    allRoadsCache = mapData.roads || [];
    communityPinsCache = mapData.community_reports || [];
    myReportsCache = mapData.my_reports || [];

    if (portalMapCtrl) {
      portalMapCtrl.renderData(allRoadsCache, communityPinsCache);
    }
    if (overviewMapCtrl) {
      overviewMapCtrl.renderData(allRoadsCache, communityPinsCache);
    }

    // Dashboard recent table
    document.getElementById("cRecentBody").innerHTML = myReportsCache.length
      ? myReportsCache.slice(0, 6).map((r) => `
        <tr>
          <td><code>${escapeHtml(r.complaint_id)}</code></td>
          <td><strong>${escapeHtml(r.road_name || r.title)}</strong><div class="text-muted" style="font-size:11.5px;">${escapeHtml(r.issue_type)}</div></td>
          <td>${escapeHtml((r.created_at || "").slice(0, 10))}</td>
          <td>${statusBadge(r.status)}</td>
        </tr>`).join("")
      : `<tr><td colspan="4" class="text-muted">No complaints submitted yet.</td></tr>`;

    // Full My Reports table
    document.getElementById("myReportsBody").innerHTML = myReportsCache.length
      ? myReportsCache.map((rep) => {
          const photosHtml = (rep.photo_urls || []).map(
            (u) => `<a href="${escapeHtml(u)}" target="_blank"><img src="${escapeHtml(u)}" alt="Damage" style="width:36px;height:36px;object-fit:cover;border-radius:4px;margin:2px;border:1px solid #CBD5E1;" /></a>`
          ).join("");
          const proofsHtml = (rep.proofs || []).map(
            (p) => `<a href="${escapeHtml(p.photo_url)}" target="_blank" class="status-badge badge-success">Completion Proof</a>`
          ).join(" ");
          return `
            <tr>
              <td><code>${escapeHtml(rep.complaint_id)}</code><div class="text-muted" style="font-size:11px;">${escapeHtml((rep.created_at || "").slice(0, 10))}</div></td>
              <td><strong>${escapeHtml(rep.road_name || rep.title)}</strong><div class="text-muted" style="font-size:12px;">${escapeHtml(rep.issue_type)}: ${escapeHtml(rep.description)}</div></td>
              <td>${escapeHtml(rep.address)}<div><code>${Number(rep.latitude).toFixed(4)}, ${Number(rep.longitude).toFixed(4)}</code></div></td>
              <td>${priorityBadge(rep.priority)}</td>
              <td>${statusBadge(rep.status)}</td>
              <td>${photosHtml || "<span class='text-muted'>No photos</span>"}<div>${proofsHtml}</div></td>
              <td>${escapeHtml(rep.admin_notes || "Pending review")}</td>
              <td><button type="button" class="btn-gov btn-gov-outline btn-sm" onclick="openTrackComplaint(${rep.report_id})">Track</button></td>
            </tr>`;
        }).join("")
      : `<tr><td colspan="8" class="text-muted text-center py-4">No reports yet. Click "Report a Road Problem" to submit one.</td></tr>`;

    // Populate Track & Live Share selectors
    const opts = myReportsCache.map((r) => `<option value="${r.report_id}">${escapeHtml(r.complaint_id)} - ${escapeHtml(r.road_name || r.title)} (${escapeHtml(r.status)})</option>`).join("");
    document.getElementById("trackComplaintSelect").innerHTML = opts || `<option value="">No complaints available</option>`;
    document.getElementById("liveShareReportSelect").innerHTML = `<option value="">-- General Live Verification Session --</option>` + opts;

    document.getElementById("loadTrackBtn").onclick = () => {
      const id = Number(document.getElementById("trackComplaintSelect").value);
      if (id) renderComplaintTrack(id);
    };
    if (myReportsCache.length) {
      renderComplaintTrack(myReportsCache[0].report_id);
    }

    // Notifications
    const notifs = dashData.notifications || [];
    const renderNotifList = (list) => list.length
      ? list.map((n) => `
        <div class="gov-alert ${n.is_read ? "gov-alert-info" : "gov-alert-warning"}" style="justify-content:space-between;">
          <div>
            <strong>${escapeHtml(n.title)}</strong>
            <div style="font-size:12.5px;">${escapeHtml(n.message)}</div>
            <div class="text-muted" style="font-size:11px;margin-top:3px;">${escapeHtml((n.created_at || "").replace("T", " ").slice(0, 19))}</div>
          </div>
          ${!n.is_read ? `<button type="button" class="btn-gov btn-gov-outline btn-sm" onclick="markNotifRead(${n.notification_id})">Mark Read</button>` : `<span class="status-badge badge-neutral">Read</span>`}
        </div>`).join("")
      : `<p class="text-muted mb-0">No notifications yet.</p>`;

    document.getElementById("cDashNotifs").innerHTML = renderNotifList(notifs.slice(0, 4));
    document.getElementById("citizenNotifsList").innerHTML = renderNotifList(notifs);
  } catch (err) {
    showToast(err.message, "error");
  }
}

function openTrackComplaint(reportId) {
  document.getElementById("trackComplaintSelect").value = String(reportId);
  renderComplaintTrack(reportId);
  window.showCitizenSection("secTrack");
}

function renderComplaintTrack(reportId) {
  const rep = myReportsCache.find((r) => r.report_id === reportId);
  const panel = document.getElementById("trackDetailPanel");
  if (!rep) {
    panel.innerHTML = `<p class="text-muted">Select a complaint above.</p>`;
    return;
  }

  const timeline = (rep.updates || []).map((u) => `
    <div style="border-left:3px solid var(--primary);padding:8px 12px;margin-bottom:8px;background:#F8FAFC;border-radius:0 6px 6px 0;">
      <div class="d-flex justify-content-between align-items-center">
        <strong>${statusBadge(u.status)}</strong>
        <span class="text-muted" style="font-size:11.5px;">${escapeHtml((u.created_at || "").replace("T", " ").slice(0, 19))} &bull; ${escapeHtml(u.updated_by)}</span>
      </div>
      <div style="font-size:13px;margin-top:4px;">${escapeHtml(u.remarks)}</div>
    </div>
  `).join("");

  const proofs = (rep.proofs || []).map((p) => `
    <div class="photo-thumb-card" style="padding:6px;">
      <a href="${escapeHtml(p.photo_url)}" target="_blank"><img src="${escapeHtml(p.photo_url)}" alt="Completion Proof" /></a>
      <div style="font-size:11px;margin-top:4px;">${escapeHtml(p.completion_remarks)}</div>
    </div>
  `).join("");

  panel.innerHTML = `
    <div class="card-panel" style="background:#F8FAFC;">
      <div class="d-flex justify-content-between align-items-start flex-wrap gap-2 mb-2">
        <div>
          <h4 style="margin:0;font-size:16px;font-weight:800;">${escapeHtml(rep.complaint_id)}: ${escapeHtml(rep.road_name || rep.title)}</h4>
          <div class="text-muted" style="font-size:12.5px;">${escapeHtml(rep.address)}</div>
        </div>
        <div class="d-flex gap-1">${priorityBadge(rep.priority)} ${statusBadge(rep.status)}</div>
      </div>
      <p style="font-size:13px;margin-bottom:10px;">${escapeHtml(rep.description)}</p>
      <h5 style="font-size:13px;font-weight:700;">Progress Timeline</h5>
      ${timeline || "<p class='text-muted'>Submitted</p>"}
      ${proofs ? `<h5 style="font-size:13px;font-weight:700;margin-top:12px;">Repair Completion Photographs</h5><div class="photo-preview-grid">${proofs}</div>` : ""}
    </div>
  `;
}

async function markNotifRead(nid) {
  await apiFetch(`/api/citizen/notifications/${nid}/read`, { method: "PUT" });
  await refreshCitizenPortal();
}
