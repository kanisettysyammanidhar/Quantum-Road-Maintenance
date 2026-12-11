/**
 * Reusable Leaflet.js Live Map renderer with multi-layer support,
 * draggable picker pin, multi-candidate search, and reverse geocoding.
 */

function conditionColor(cond) {
  const map = {
    Critical: "#DC2626",
    Poor: "#F59E0B",
    Moderate: "#2563EB",
    Good: "#16A34A",
  };
  return map[cond] || "#64748B";
}

function complaintMarkerColor(rep) {
  if (rep.status === "Completed") return "#16A34A";       // Green: Completed
  if (rep.priority === "Emergency" || rep.severity === "Critical") return "#DC2626"; // Red: Emergency/Critical
  if (rep.priority === "High" || rep.severity === "High") return "#F97316";         // Orange: High
  if (rep.status === "Pending" || rep.status === "Submitted") return "#2563EB";     // Blue: Pending Verification
  return "#EAB308";                                                                 // Yellow: Medium
}

function initLiveMap(containerId, options = {}) {
  if (!window.L) return null;
  const el = document.getElementById(containerId);
  if (!el) return null;

  const map = L.map(containerId, {
    center: options.center || [12.9716, 77.5946],
    zoom: options.zoom || 12,
    scrollWheelZoom: options.scrollWheelZoom !== false,
  });

  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: "&copy; OpenStreetMap contributors",
  }).addTo(map);

  const roadLayer = L.layerGroup().addTo(map);
  const reportLayer = L.layerGroup().addTo(map);
  const scheduledLayer = L.layerGroup().addTo(map);
  const completedLayer = L.layerGroup().addTo(map);
  const liveCitizenLayer = L.layerGroup().addTo(map);
  const pickerLayer = L.layerGroup().addTo(map);

  let draggableMarker = null;

  function _createRoadCircle(r, fillColorOverride = null) {
    const color = fillColorOverride || conditionColor(r.road_condition);
    const marker = L.circleMarker([r.latitude, r.longitude], {
      radius: r.emergency_route ? 10 : 8,
      color: "#0F172A",
      weight: r.emergency_route ? 2.5 : 1.5,
      fillColor: color,
      fillOpacity: 0.9,
    });
    const schedInfo = r.active_schedule
      ? `<br/><b>Scheduled:</b> ${escapeHtml(r.active_schedule.maintenance_date)} (${escapeHtml(r.active_schedule.start_time)}-${escapeHtml(r.active_schedule.end_time)})`
      : "";
    marker.bindPopup(`
      <div style="font-size:12.5px;line-height:1.45;min-width:190px;">
        <strong>${escapeHtml(r.road_name)}</strong><br/>
        <span style="color:#64748B;">${escapeHtml(r.location)} (${escapeHtml(r.area)})</span><br/>
        <b>Condition:</b> ${escapeHtml(r.road_condition)} &bull; <b>Traffic:</b> ${escapeHtml(r.traffic_level)}<br/>
        <b>Status:</b> ${escapeHtml(r.maintenance_status)}
        ${r.emergency_route ? '<br/><span style="color:#DC2626;font-weight:700;">Emergency Route</span>' : ""}
        ${schedInfo}
      </div>
    `);
    return marker;
  }

  return {
    map,
    layers: {
      roads: roadLayer,
      complaints: reportLayer,
      scheduled: scheduledLayer,
      completed: completedLayer,
      liveCitizens: liveCitizenLayer,
    },
    setLayerVisible(layerName, visible) {
      const layer = this.layers[layerName];
      if (!layer) return;
      if (visible && !map.hasLayer(layer)) map.addLayer(layer);
      if (!visible && map.hasLayer(layer)) map.removeLayer(layer);
    },
    renderData(roads = [], reports = [], onComplaintClick = null) {
      roadLayer.clearLayers();
      reportLayer.clearLayers();
      const bounds = [];

      roads.forEach((r) => {
        if (r.latitude == null || r.longitude == null) return;
        _createRoadCircle(r).addTo(roadLayer);
        bounds.push([r.latitude, r.longitude]);
      });

      reports.forEach((rep) => {
        if (rep.latitude == null || rep.longitude == null) return;
        const col = complaintMarkerColor(rep);
        const pinIcon = L.divIcon({
          className: "citizen-pin-icon",
          html: `<div style="width:18px;height:18px;border-radius:4px;transform:rotate(45deg);background:${col};border:2px solid #fff;box-shadow:0 2px 5px rgba(0,0,0,0.45);"></div>`,
          iconSize: [18, 18],
          iconAnchor: [9, 9],
        });
        const marker = L.marker([rep.latitude, rep.longitude], { icon: pinIcon });
        const cid = rep.complaint_id || `CMP-${rep.report_id}`;
        const thumbUrl = (rep.photo_urls && rep.photo_urls.length) ? rep.photo_urls[0] : "";
        const thumbHtml = thumbUrl
          ? `<div style="margin-top:6px;"><img src="${escapeHtml(thumbUrl)}" alt="Road photo" style="width:190px;height:110px;object-fit:cover;border-radius:6px;border:1px solid #CBD5E1;" /></div>`
          : "";
        marker.bindPopup(`
          <div style="font-size:12.5px;line-height:1.45;min-width:205px;">
            <span style="color:${col};font-weight:700;">[${escapeHtml(cid)} &bull; ${escapeHtml(rep.priority || rep.severity)}]</span><br/>
            <strong>${escapeHtml(rep.road_name || rep.title)}</strong><br/>
            <span style="color:#64748B;">${escapeHtml(rep.location_name)}</span><br/>
            <b>Problem:</b> ${escapeHtml(rep.issue_type)}<br/>
            <b>Status:</b> ${escapeHtml(rep.status)}
            ${thumbHtml}
          </div>
        `);
        if (typeof onComplaintClick === "function") {
          marker.on("click", () => onComplaintClick(rep));
        }
        marker.addTo(reportLayer);
        bounds.push([rep.latitude, rep.longitude]);
      });

      if (bounds.length && options.fitBounds !== false) {
        map.fitBounds(bounds, { padding: [24, 24], maxZoom: 13 });
      }
    },
    renderAdminLayers(data, onComplaintClick = null) {
      roadLayer.clearLayers();
      reportLayer.clearLayers();
      scheduledLayer.clearLayers();
      completedLayer.clearLayers();
      liveCitizenLayer.clearLayers();
      const bounds = [];

      const layers = data.layers || {};
      (layers.damaged_roads || []).forEach((r) => {
        _createRoadCircle(r).addTo(roadLayer);
        bounds.push([r.latitude, r.longitude]);
      });
      (layers.scheduled_maintenance || []).forEach((r) => {
        _createRoadCircle(r, "#2563EB").addTo(scheduledLayer);
        bounds.push([r.latitude, r.longitude]);
      });
      (layers.completed_maintenance || []).forEach((r) => {
        _createRoadCircle(r, "#16A34A").addTo(completedLayer);
        bounds.push([r.latitude, r.longitude]);
      });

      (data.complaints || []).forEach((rep) => {
        if (rep.latitude == null || rep.longitude == null) return;
        const col = complaintMarkerColor(rep);
        const pinIcon = L.divIcon({
          className: "citizen-pin-icon",
          html: `<div style="width:18px;height:18px;border-radius:4px;transform:rotate(45deg);background:${col};border:2px solid #fff;box-shadow:0 2px 5px rgba(0,0,0,0.45);"></div>`,
          iconSize: [18, 18],
          iconAnchor: [9, 9],
        });
        const marker = L.marker([rep.latitude, rep.longitude], { icon: pinIcon });
        const thumbUrl = (rep.photo_urls && rep.photo_urls.length) ? rep.photo_urls[0] : "";
        const photoCount = (rep.photo_urls || []).length;
        const thumbHtml = thumbUrl
          ? `<div style="margin-top:6px;"><img src="${escapeHtml(thumbUrl)}" alt="Uploaded road photo" style="width:200px;height:115px;object-fit:cover;border-radius:6px;border:1px solid #CBD5E1;" /><div style="font-size:11px;color:#475569;">${photoCount} uploaded photo(s) &bull; Click pin to inspect</div></div>`
          : `<div style="margin-top:4px;font-size:11px;color:#94A3B8;">No photo attached</div>`;
        marker.bindPopup(`
          <div style="font-size:12.5px;line-height:1.45;min-width:210px;">
            <strong style="color:${col};">${escapeHtml(rep.complaint_id)}</strong><br/>
            <b>${escapeHtml(rep.road_name || rep.title)}</b><br/>
            Status: ${escapeHtml(rep.status)} | Priority: ${escapeHtml(rep.priority)}
            ${thumbHtml}
          </div>
        `);
        if (typeof onComplaintClick === "function") {
          marker.on("click", () => onComplaintClick(rep));
        }
        marker.addTo(reportLayer);
        bounds.push([rep.latitude, rep.longitude]);
      });

      (layers.citizen_live_locations || []).forEach((sess) => {
        if (sess.latest_latitude == null || sess.latest_longitude == null) return;
        const liveIcon = L.divIcon({
          className: "live-citizen-pin",
          html: `<div style="width:20px;height:20px;border-radius:50%;background:#0D9488;border:3px solid #fff;box-shadow:0 0 0 3px rgba(13,148,136,0.35);"></div>`,
          iconSize: [20, 20],
          iconAnchor: [10, 10],
        });
        const marker = L.marker([sess.latest_latitude, sess.latest_longitude], { icon: liveIcon });
        marker.bindPopup(`
          <div style="font-size:12.5px;line-height:1.45;min-width:200px;">
            <span style="color:#0D9488;font-weight:700;">LIVE CITIZEN LOCATION</span><br/>
            <b>Citizen:</b> ${escapeHtml(sess.citizen_name || "-")}<br/>
            <b>Complaint:</b> ${escapeHtml(sess.complaint_id || "General Session")}<br/>
            <b>Lat/Lng:</b> ${Number(sess.latest_latitude).toFixed(5)}, ${Number(sess.latest_longitude).toFixed(5)}<br/>
            <b>Last Updated:</b> ${escapeHtml((sess.last_updated_at || "").replace("T", " ").slice(0, 19))}<br/>
            <b>Session:</b> ${escapeHtml(sess.sharing_status)}
          </div>
        `);
        marker.addTo(liveCitizenLayer);
        bounds.push([sess.latest_latitude, sess.latest_longitude]);
      });

      if (bounds.length && options.fitBounds !== false) {
        map.fitBounds(bounds, { padding: [24, 24], maxZoom: 13 });
      }
    },
    setPickerPin(lat, lng, label = "Damaged Road Location Pin", pan = true, onDragEnd = null) {
      pickerLayer.clearLayers();
      draggableMarker = L.marker([lat, lng], { draggable: Boolean(onDragEnd) });
      draggableMarker.bindPopup(
        `<strong>${escapeHtml(label)}</strong><br/>Lat: ${Number(lat).toFixed(5)}, Lng: ${Number(lng).toFixed(5)}`
      );
      if (typeof onDragEnd === "function") {
        draggableMarker.on("dragend", (ev) => {
          const pos = ev.target.getLatLng();
          onDragEnd(pos.lat, pos.lng);
        });
      }
      draggableMarker.addTo(pickerLayer);
      draggableMarker.openPopup();
      if (pan && map) {
        map.flyTo([lat, lng], Math.max(map.getZoom(), 15), { duration: 0.6 });
      }
    },
  };
}

async function searchLocationCandidates(query) {
  const q = (query || "").trim();
  if (q.length < 2) return [];
  try {
    const res = await apiFetch(`/api/maps/geocode?q=${encodeURIComponent(q)}`);
    return res.candidates || [];
  } catch {
    return [];
  }
}

async function reverseGeocodeCoords(lat, lng) {
  try {
    return await apiFetch(`/api/maps/reverse-geocode?lat=${encodeURIComponent(lat)}&lng=${encodeURIComponent(lng)}`);
  } catch {
    return null;
  }
}

async function geocodeAddress(query) {
  const candidates = await searchLocationCandidates(query);
  return candidates.length ? candidates[0] : null;
}
