document.addEventListener("DOMContentLoaded", async () => {
  const user = await ensureAuthenticated(
    "User Profile",
    "Administrator Identity, Contact Information & Account Security"
  );
  if (!user) return;

  await loadProfile();

  document.getElementById("profileForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errBox = document.getElementById("profileError");
    errBox.classList.add("d-none");

    try {
      const res = await apiFetch("/api/profile", {
        method: "PUT",
        body: JSON.stringify({
          username: document.getElementById("profUsername").value.trim(),
          full_name: document.getElementById("profFullName").value.trim(),
          email: document.getElementById("profEmail").value.trim(),
          phone: document.getElementById("profPhone").value.trim(),
          role: document.getElementById("profRole").value.trim(),
          department: document.getElementById("profDepartment").value.trim(),
          bio: document.getElementById("profBio").value.trim(),
        }),
      });
      renderProfileBanner(res.profile);
      const topName = document.getElementById("loggedInUsername");
      if (topName) topName.textContent = res.profile.full_name || res.profile.username;
      showToast("Profile updated successfully.", "success");
    } catch (err) {
      errBox.textContent = err.message;
      errBox.classList.remove("d-none");
    }
  });

  document.getElementById("profilePasswordForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch("/api/auth/change-password", {
        method: "POST",
        body: JSON.stringify({
          current_password: document.getElementById("profCurPass").value,
          new_password: document.getElementById("profNewPass").value,
        }),
      });
      document.getElementById("profilePasswordForm").reset();
      showToast("Password updated successfully.", "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  });
});

async function loadProfile() {
  try {
    const res = await apiFetch("/api/profile");
    const p = res.profile;
    renderProfileBanner(p);
    document.getElementById("profUsername").value = p.username || "";
    document.getElementById("profFullName").value = p.full_name || "";
    document.getElementById("profEmail").value = p.email || "";
    document.getElementById("profPhone").value = p.phone || "";
    document.getElementById("profRole").value = p.role || "";
    document.getElementById("profDepartment").value = p.department || "";
    document.getElementById("profBio").value = p.bio || "";
  } catch (err) {
    showToast(err.message, "error");
  }
}

function renderProfileBanner(p) {
  const displayName = p.full_name || p.username || "Syam";
  const initials = displayName
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0].toUpperCase())
    .join("") || "S";

  document.getElementById("profileAvatar").textContent = initials;
  document.getElementById("profileDisplayName").textContent = displayName;
  document.getElementById("profileDisplayUsername").textContent = p.username || "";
  document.getElementById("profileDisplayRole").textContent = p.role || "";
  document.getElementById("profileDisplayDept").textContent = p.department || "";
  document.getElementById("profileDisplayEmail").textContent = p.email || "-";
  document.getElementById("profileDisplayPhone").textContent = p.phone || "-";
  const datePart = p.created_at ? p.created_at.slice(0, 10) : "-";
  document.getElementById("profileCreatedAt").textContent = `Member since ${datePart}`;
}
