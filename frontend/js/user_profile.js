document.addEventListener("DOMContentLoaded", async () => {
  if (window.lucide) window.lucide.createIcons();

  try {
    const sess = await apiFetch("/api/user/session");
    if (!sess.authenticated) {
      window.location.href = "user_login.html";
      return;
    }
  } catch {
    window.location.href = "user_login.html";
    return;
  }

  document.getElementById("userLogoutBtn").addEventListener("click", async () => {
    await apiFetch("/api/user/logout", { method: "POST" });
    window.location.href = "user_login.html";
  });

  await loadCitizenProfile();

  document.getElementById("userProfileForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errBox = document.getElementById("uProfError");
    errBox.classList.add("d-none");

    try {
      const res = await apiFetch("/api/user/profile", {
        method: "PUT",
        body: JSON.stringify({
          full_name: document.getElementById("uProfFullName").value.trim(),
          username: document.getElementById("uProfUsername").value.trim(),
          email: document.getElementById("uProfEmail").value.trim(),
          phone: document.getElementById("uProfPhone").value.trim(),
          address: document.getElementById("uProfAddress").value.trim(),
          bio: document.getElementById("uProfBio").value.trim(),
        }),
      });
      renderCitizenBanner(res.profile);
      showToast("Your user profile has been updated.", "success");
    } catch (err) {
      errBox.textContent = err.message;
      errBox.classList.remove("d-none");
    }
  });

  document.getElementById("userPassForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch("/api/user/change-password", {
        method: "POST",
        body: JSON.stringify({
          current_password: document.getElementById("uCurPass").value,
          new_password: document.getElementById("uNewPass").value,
        }),
      });
      document.getElementById("userPassForm").reset();
      showToast("Password changed successfully.", "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  });
});

async function loadCitizenProfile() {
  try {
    const res = await apiFetch("/api/user/profile");
    const p = res.profile;
    renderCitizenBanner(p);
    document.getElementById("uProfFullName").value = p.full_name || "";
    document.getElementById("uProfUsername").value = p.username || "";
    document.getElementById("uProfEmail").value = p.email || "";
    document.getElementById("uProfPhone").value = p.phone || "";
    document.getElementById("uProfAddress").value = p.address || "";
    document.getElementById("uProfBio").value = p.bio || "";
  } catch (err) {
    showToast(err.message, "error");
  }
}

function renderCitizenBanner(p) {
  const name = p.full_name || p.username || "Citizen";
  const initials = name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("") || "C";
  document.getElementById("uProfAvatar").textContent = initials;
  document.getElementById("uProfDisplayName").textContent = name;
  document.getElementById("uProfDisplayUsername").textContent = p.username || "";
  document.getElementById("uProfDisplayEmail").textContent = p.email || "";
  document.getElementById("uProfReportCount").textContent = `${p.report_count ?? 0} Reports Submitted`;
  document.getElementById("uProfMemberSince").textContent = `Member since ${p.created_at ? p.created_at.slice(0, 10) : "-"}`;
}
