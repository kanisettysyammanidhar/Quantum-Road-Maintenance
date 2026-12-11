document.addEventListener("DOMContentLoaded", async () => {
  if (window.lucide) {
    window.lucide.createIcons();
  }

  // Load live map preview if present on user_login.html
  const mapEl = document.getElementById("userLoginLiveMap");
  if (mapEl && typeof initLiveMap === "function") {
    const mapCtrl = initLiveMap("userLoginLiveMap", { zoom: 12 });
    try {
      const data = await apiFetch("/api/public/map-overview");
      if (mapCtrl) mapCtrl.renderData(data.roads || [], data.reports || []);
      const badge = document.getElementById("publicMapStats");
      if (badge) {
        badge.textContent = `${(data.roads || []).length} Roads | ${(data.reports || []).length} Issue Pins`;
      }
    } catch {
      const badge = document.getElementById("publicMapStats");
      if (badge) badge.textContent = "Map unavailable";
    }
  }

  // Citizen Login form
  const loginForm = document.getElementById("userLoginForm");
  if (loginForm) {
    try {
      const sess = await apiFetch("/api/user/session");
      if (sess.authenticated) {
        window.location.href = "user_portal.html";
        return;
      }
    } catch {
      // Not logged in
    }

    const toggleResetBtn = document.getElementById("toggleResetBtn");
    const resetPanel = document.getElementById("passwordResetPanel");
    if (toggleResetBtn && resetPanel) {
      toggleResetBtn.addEventListener("click", () => resetPanel.classList.toggle("d-none"));
    }

    const reqResetBtn = document.getElementById("requestResetBtn");
    const confResetBtn = document.getElementById("confirmResetBtn");
    const resetMsg = document.getElementById("resetMsg");
    if (reqResetBtn) {
      reqResetBtn.addEventListener("click", async () => {
        resetMsg.classList.add("d-none");
        try {
          const res = await apiFetch("/api/citizen/password-reset/request", {
            method: "POST",
            body: JSON.stringify({
              email: document.getElementById("rstEmail").value.trim(),
              phone: document.getElementById("rstPhone").value.trim(),
            }),
          });
          resetMsg.className = "gov-alert gov-alert-info";
          resetMsg.innerHTML = `${escapeHtml(res.message)}<br/><strong>Code:</strong> <code>${escapeHtml(res.verification_code)}</code>`;
          resetMsg.classList.remove("d-none");
          document.getElementById("confirmResetFields").classList.remove("d-none");
        } catch (err) {
          resetMsg.className = "gov-alert gov-alert-danger";
          resetMsg.textContent = err.message;
          resetMsg.classList.remove("d-none");
        }
      });
    }
    if (confResetBtn) {
      confResetBtn.addEventListener("click", async () => {
        try {
          const res = await apiFetch("/api/citizen/password-reset/confirm", {
            method: "POST",
            body: JSON.stringify({
              email: document.getElementById("rstEmail").value.trim(),
              verification_code: document.getElementById("rstCode").value.trim(),
              new_password: document.getElementById("rstNewPass").value,
            }),
          });
          resetMsg.className = "gov-alert gov-alert-success";
          resetMsg.textContent = res.message;
          resetMsg.classList.remove("d-none");
        } catch (err) {
          resetMsg.className = "gov-alert gov-alert-danger";
          resetMsg.textContent = err.message;
          resetMsg.classList.remove("d-none");
        }
      });
    }

    loginForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const errBox = document.getElementById("userLoginError");
      errBox.classList.add("d-none");
      const btn = document.getElementById("userLoginBtn");
      btn.disabled = true;
      btn.textContent = "Signing in...";

      try {
        await apiFetch("/api/citizen/login", {
          method: "POST",
          body: JSON.stringify({
            username: document.getElementById("userLoginIdent").value.trim(),
            password: document.getElementById("userLoginPass").value,
          }),
        });
        window.location.href = "user_portal.html";
      } catch (err) {
        errBox.textContent = err.message || "Login failed.";
        errBox.classList.remove("d-none");
        btn.disabled = false;
        btn.innerHTML = '<i data-lucide="log-in" style="width:16px;height:16px;"></i> Sign In to Citizen Portal';
        if (window.lucide) window.lucide.createIcons();
      }
    });
  }

  // Citizen Registration form with Mandatory Email OTP
  const regForm = document.getElementById("registerForm");
  if (regForm) {
    const sendOtpBtn = document.getElementById("sendRegOtpBtn");
    const otpNotice = document.getElementById("regOtpNotice");
    let otpCooldownTimer = null;

    if (sendOtpBtn) {
      sendOtpBtn.addEventListener("click", async () => {
        const errBox = document.getElementById("regError");
        errBox.classList.add("d-none");
        otpNotice.classList.add("d-none");
        const email = document.getElementById("regEmail").value.trim();
        const fullName = document.getElementById("regFullName").value.trim();
        if (!email) {
          errBox.textContent = "Please enter your email address first to receive the verification OTP.";
          errBox.classList.remove("d-none");
          return;
        }

        sendOtpBtn.disabled = true;
        sendOtpBtn.textContent = "Sending OTP...";
        try {
          const res = await apiFetch("/api/citizen/register/send-otp", {
            method: "POST",
            body: JSON.stringify({ email, full_name: fullName }),
          });
          otpNotice.className = "gov-alert gov-alert-info mb-2";
          otpNotice.innerHTML =
            res.delivery_mode === "academic_preview" && res.preview_otp
              ? `${escapeHtml(res.message)}<br/><strong>Verification OTP:</strong> <code>${escapeHtml(res.preview_otp)}</code>`
              : escapeHtml(res.message);
          otpNotice.classList.remove("d-none");

          let secs = 30;
          if (otpCooldownTimer) clearInterval(otpCooldownTimer);
          sendOtpBtn.textContent = `Resend OTP (${secs}s)`;
          otpCooldownTimer = setInterval(() => {
            secs -= 1;
            if (secs <= 0) {
              clearInterval(otpCooldownTimer);
              sendOtpBtn.disabled = false;
              sendOtpBtn.textContent = "Resend Email OTP";
            } else {
              sendOtpBtn.textContent = `Resend OTP (${secs}s)`;
            }
          }, 1000);
        } catch (err) {
          otpNotice.className = "gov-alert gov-alert-danger mb-2";
          otpNotice.textContent = err.message || "Failed to send OTP.";
          otpNotice.classList.remove("d-none");
          sendOtpBtn.disabled = false;
          sendOtpBtn.textContent = "Send Email OTP";
        }
      });
    }

    regForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const errBox = document.getElementById("regError");
      const okBox = document.getElementById("regSuccess");
      errBox.classList.add("d-none");
      okBox.classList.add("d-none");

      const otp = document.getElementById("regOtp") ? document.getElementById("regOtp").value.trim() : "";
      if (!otp || otp.length < 6) {
        errBox.textContent = "Please request and enter the 6-digit Email OTP before registering.";
        errBox.classList.remove("d-none");
        return;
      }

      const pass = document.getElementById("regPassword").value;
      const conf = document.getElementById("regConfirm").value;
      if (pass !== conf) {
        errBox.textContent = "Passwords do not match.";
        errBox.classList.remove("d-none");
        return;
      }

      const btn = document.getElementById("registerBtn");
      btn.disabled = true;
      btn.textContent = "Verifying OTP & Creating account...";

      try {
        await apiFetch("/api/citizen/register", {
          method: "POST",
          body: JSON.stringify({
            full_name: document.getElementById("regFullName").value.trim(),
            email: document.getElementById("regEmail").value.trim(),
            phone: document.getElementById("regPhone").value.trim(),
            otp,
            password: pass,
            confirm_password: conf,
          }),
        });
        okBox.textContent = "Email verified and registration successful! Redirecting to Citizen Login...";
        okBox.classList.remove("d-none");
        setTimeout(() => { window.location.href = "user_login.html"; }, 1200);
      } catch (err) {
        errBox.textContent = err.message || "Registration failed.";
        errBox.classList.remove("d-none");
        btn.disabled = false;
        btn.innerHTML = '<i data-lucide="check-circle"></i> Register Citizen Account';
        if (window.lucide) window.lucide.createIcons();
      }
    });
  }
});
