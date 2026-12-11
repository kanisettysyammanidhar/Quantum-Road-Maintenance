/**
 * Shared layout, CSRF-aware API client, authentication guard, and UI helpers.
 */

const NAV_ITEMS = [
  { section: "Overview" },
  { href: "dashboard.html", label: "Dashboard", icon: "layout-dashboard" },
  { href: "reports.html", label: "Reports & Alerts", icon: "file-bar-chart" },

  { section: "Citizen Complaints & Maps" },
  { href: "admin_map.html", label: "Admin Map & Complaints", icon: "map-pin" },
  { href: "admin_users.html", label: "Users & Complaint Triage", icon: "user-check" },
  { href: "admin_database.html", label: "Database Management", icon: "database" },

  { section: "Infrastructure & Data" },
  { href: "roads.html", label: "Road Management", icon: "map" },
  { href: "road_form.html", label: "Add / Edit Road", icon: "plus-circle" },
  { href: "traffic.html", label: "Traffic Analysis", icon: "activity" },
  { href: "maintenance.html", label: "Maintenance Log", icon: "wrench" },
  { href: "teams.html", label: "Maintenance Teams", icon: "users" },

  { section: "Optimization Engines" },
  { href: "quantum_optimization.html", label: "Quantum QAOA", icon: "cpu" },
  { href: "classical_optimization.html", label: "Classical Solver", icon: "sliders" },
  { href: "scheduling.html", label: "Smart Scheduling", icon: "calendar-check" },
  { href: "schedules.html", label: "Schedule Results", icon: "table" },
  { href: "comparison.html", label: "Classical vs Quantum", icon: "git-compare" },
  { href: "simulation.html", label: "What-If Simulation", icon: "flask-conical" },
  { href: "explainable.html", label: "Explainable AI", icon: "message-square-text" },

  { section: "System & Portals" },
  { href: "profile.html", label: "Admin Profile", icon: "user" },
  { href: "settings.html", label: "Settings & 2FA", icon: "settings" },
  { href: "user_login.html", label: "Citizen Portal Login", icon: "external-link" },
  { href: "team_login.html", label: "Team Portal Login", icon: "truck" },
];

let cachedCsrfToken = null;

async function ensureCsrfTokenClient() {
  if (cachedCsrfToken) return cachedCsrfToken;
  try {
    const res = await fetch("/api/csrf-token", { credentials: "include" });
    if (res.ok) {
      const d = await res.json();
      cachedCsrfToken = d.csrf_token || null;
    }
  } catch {
    // Ignore
  }
  return cachedCsrfToken;
}

async function apiFetch(url, options = {}) {
  const method = (options.method || "GET").toUpperCase();
  const isFormData = typeof FormData !== "undefined" && options.body instanceof FormData;
  const headers = { ...(options.headers || {}) };
  if (!isFormData && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }

  if (["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
    const token = await ensureCsrfTokenClient();
    if (token) headers["X-CSRF-Token"] = token;
  }

  const response = await fetch(url, {
    credentials: "include",
    ...options,
    method,
    headers,
  });

  if (response.status === 401 && !window.location.pathname.endsWith("login.html") && !window.location.pathname.endsWith("user_login.html") && !window.location.pathname.endsWith("team_login.html")) {
    if (window.location.pathname.includes("user_")) {
      window.location.href = "user_login.html";
    } else if (window.location.pathname.includes("team_")) {
      window.location.href = "team_login.html";
    } else {
      window.location.href = "login.html";
    }
    throw new Error("Session expired. Redirecting to login.");
  }

  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    const data = await response.json();
    if (data && data.csrf_token) {
      cachedCsrfToken = data.csrf_token;
    }
    if (!response.ok) {
      const err = new Error(data.error || `Request failed (${response.status})`);
      err.status = response.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  if (!response.ok) {
    throw new Error(`Request failed (${response.status})`);
  }
  return response;
}

function showToast(message, type = "info") {
  let container = document.getElementById("toastContainer");
  if (!container) {
    container = document.createElement("div");
    container.id = "toastContainer";
    container.className = "toast-container-gov";
    document.body.appendChild(container);
  }
  const toast = document.createElement("div");
  toast.className = `toast-gov toast-${type}`;
  toast.textContent = message;
  container.appendChild(toast);
  setTimeout(() => toast.remove(), 4200);
}

function formatCurrency(val) {
  const num = Number(val || 0);
  return "INR " + num.toLocaleString("en-IN", { maximumFractionDigits: 0 });
}

function priorityBadge(priority) {
  const map = {
    Emergency: "badge-danger",
    Critical: "badge-danger",
    High: "badge-warning",
    Medium: "badge-primary",
    Low: "badge-neutral",
  };
  return `<span class="status-badge ${map[priority] || "badge-neutral"}">${escapeHtml(priority)}</span>`;
}

function conditionBadge(cond) {
  const map = {
    Critical: "badge-danger",
    Poor: "badge-warning",
    Moderate: "badge-primary",
    Good: "badge-success",
  };
  return `<span class="status-badge ${map[cond] || "badge-neutral"}">${escapeHtml(cond)}</span>`;
}

function statusBadge(status) {
  const map = {
    Completed: "badge-success",
    Approved: "badge-success",
    Verified: "badge-success",
    Resolved: "badge-success",
    Active: "badge-success",
    "In Progress": "badge-teal",
    Scheduled: "badge-primary",
    Recommended: "badge-primary",
    "Under Review": "badge-primary",
    Pending: "badge-warning",
    Submitted: "badge-warning",
    Busy: "badge-warning",
    Stopped: "badge-neutral",
    Expired: "badge-neutral",
    "On Leave": "badge-neutral",
    Cancelled: "badge-danger",
    Rejected: "badge-danger",
    Disabled: "badge-danger",
    Suspended: "badge-danger",
    "Disabled by Admin": "badge-danger",
    Available: "badge-success",
    Feasible: "badge-success",
    Infeasible: "badge-danger",
  };
  const cls = map[status] || (String(status).includes("Fallback") ? "badge-warning" : "badge-neutral");
  return `<span class="status-badge ${cls}">${escapeHtml(status)}</span>`;
}

function trafficBadge(level) {
  const map = {
    High: "badge-danger",
    Medium: "badge-warning",
    Low: "badge-success",
  };
  return `<span class="status-badge ${map[level] || "badge-neutral"}">${escapeHtml(level)}</span>`;
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function renderAppShell(pageTitle, pageSubtitle = "UC-057: Intelligent Roadwork Scheduling & Traffic Minimization") {
  const currentFile = window.location.pathname.split("/").pop() || "dashboard.html";

  let navHtml = "";
  for (const item of NAV_ITEMS) {
    if (item.section) {
      navHtml += `<li class="sidebar-section-title">${item.section}</li>`;
    } else {
      const active = currentFile === item.href ? "active" : "";
      navHtml += `
        <li>
          <a href="${item.href}" class="${active}">
            <i data-lucide="${item.icon}"></i>
            <span>${item.label}</span>
          </a>
        </li>`;
    }
  }

  const sidebar = document.getElementById("appSidebar");
  if (sidebar) {
    sidebar.innerHTML = `
      <div class="sidebar-brand">
        <div class="brand-icon"><i data-lucide="atom"></i></div>
        <div>
          <h1>QuantumRoad AI</h1>
          <span>Admin Authority Portal</span>
        </div>
      </div>
      <ul class="sidebar-nav">${navHtml}</ul>
    `;

    let backdrop = document.getElementById("sidebarBackdrop");
    if (!backdrop) {
      backdrop = document.createElement("div");
      backdrop.id = "sidebarBackdrop";
      backdrop.className = "sidebar-backdrop";
      document.body.appendChild(backdrop);
    }
    backdrop.addEventListener("click", () => {
      sidebar.classList.remove("open");
      backdrop.classList.remove("show");
    });
  }

  const topbar = document.getElementById("appTopbar");
  if (topbar) {
    topbar.innerHTML = `
      <div class="topbar-left">
        <button class="mobile-menu-btn" id="mobileMenuBtn" type="button" aria-label="Toggle Menu">
          <i data-lucide="menu"></i>
        </button>
        <div>
          <h2 class="topbar-title">${escapeHtml(pageTitle)}</h2>
          <div class="topbar-subtitle">${escapeHtml(pageSubtitle)}</div>
        </div>
      </div>
      <div class="topbar-right">
        <span class="status-badge badge-teal d-none d-md-inline-flex">Role: ADMIN</span>
        <a href="profile.html" class="user-pill" style="text-decoration:none;color:inherit;" title="View Admin Profile">
          <i data-lucide="user-circle" style="width:16px;height:16px;color:var(--primary)"></i>
          <span id="loggedInUsername">syam</span>
        </a>
        <button id="logoutBtn" class="btn-gov btn-gov-outline btn-sm" type="button">
          <i data-lucide="log-out" style="width:14px;height:14px"></i> Logout
        </button>
      </div>
    `;
  }

  const menuBtn = document.getElementById("mobileMenuBtn");
  const backdrop = document.getElementById("sidebarBackdrop");
  if (menuBtn && sidebar) {
    menuBtn.addEventListener("click", () => {
      sidebar.classList.toggle("open");
      if (backdrop) backdrop.classList.toggle("show");
    });
  }

  const logoutBtn = document.getElementById("logoutBtn");
  if (logoutBtn) {
    logoutBtn.addEventListener("click", async () => {
      try {
        await apiFetch("/api/logout", { method: "POST" });
      } finally {
        window.location.href = "login.html";
      }
    });
  }

  if (window.lucide) {
    window.lucide.createIcons();
  }
}

async function ensureAuthenticated(pageTitle, pageSubtitle) {
  renderAppShell(pageTitle, pageSubtitle);
  try {
    const sess = await apiFetch("/api/session");
    if (!sess.authenticated || sess.role !== "ADMIN") {
      window.location.href = "login.html";
      return null;
    }
    if (sess.csrf_token) cachedCsrfToken = sess.csrf_token;
    const nameEl = document.getElementById("loggedInUsername");
    if (nameEl && sess.user) {
      nameEl.textContent = sess.user.full_name || sess.user.username;
    }
    return sess.user;
  } catch {
    window.location.href = "login.html";
    return null;
  }
}
