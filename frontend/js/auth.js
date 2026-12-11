document.addEventListener("DOMContentLoaded", async () => {
  if (window.lucide) {
    window.lucide.createIcons();
  }

  const mapEl = document.getElementById("adminLoginLiveMap");
  if (mapEl && typeof initLiveMap === "function") {
    const mapCtrl = initLiveMap("adminLoginLiveMap", { zoom: 12 });
    try {
      const data = await apiFetch("/api/public/map-overview");
      if (mapCtrl) mapCtrl.renderData(data.roads || [], data.reports || []);
      const badge = document.getElementById("adminLoginMapStats");
      if (badge) {
        badge.textContent = `${(data.roads || []).length} Roads | ${(data.reports || []).length} Issue Pins`;
      }
    } catch {
      const badge = document.getElementById("adminLoginMapStats");
      if (badge) badge.textContent = "Map unavailable";
    }
  }

  try {
    const sess = await apiFetch("/api/session");
    if (sess.authenticated) {
      window.location.href = "dashboard.html";
      return;
    }
  } catch {
    // Not logged in
  }

  const form = document.getElementById("loginForm");
  const errorBox = document.getElementById("loginError");

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    errorBox.classList.add("d-none");
    const username = document.getElementById("username").value.trim();
    const password = document.getElementById("password").value;

    const btn = document.getElementById("loginBtn");
    btn.disabled = true;
    btn.textContent = "Signing in...";

    try {
      await apiFetch("/api/admin/login", {
        method: "POST",
        body: JSON.stringify({
          username,
          password,
          two_factor_code: document.getElementById("twoFactorCode") ? document.getElementById("twoFactorCode").value.trim() : "",
        }),
      });
      window.location.href = "dashboard.html";
    } catch (err) {
      if (err.data && err.data.requires_2fa) {
        const twoFaWrap = document.getElementById("twoFaWrap");
        if (twoFaWrap) twoFaWrap.classList.remove("d-none");
      }
      errorBox.textContent = err.message || "Invalid credentials.";
      errorBox.classList.remove("d-none");
      btn.disabled = false;
      btn.innerHTML = '<i data-lucide="log-in" style="width:16px;height:16px;"></i> Sign In to Authority Portal';
      if (window.lucide) window.lucide.createIcons();
    }
  });
});
