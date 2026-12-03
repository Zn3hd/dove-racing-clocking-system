"use strict";
/* Public sign-up: ask to join a club. Nothing is stored in the browser; the password is sent once
   over HTTPS and never kept. The chairman approves every request (docs/adr/0008). */
(() => {
  const $ = (id) => document.getElementById(id);
  const form = $("register-form");
  const location = { latitude: null, longitude: null };

  async function json(path, options = {}) {
    const response = await fetch(path, { credentials: "omit", cache: "no-store", redirect: "error",
      headers: { "Content-Type": "application/json" }, ...options });
    let data = {};
    try { data = await response.json(); } catch { /* status still decides */ }
    if (!response.ok) {
      const detail = typeof data.detail === "string" ? data.detail
        : Array.isArray(data.detail) ? "Check the highlighted fields: " + data.detail.map((d) => (d.loc || []).slice(-1)[0]).join(", ")
        : (window.HumanError ? HumanError.forStatus(response.status) : "Request failed (" + response.status + ")");
      throw new Error(response.status === 429 ? "Too many attempts. Wait a minute and try again." : detail);
    }
    return data;
  }

  async function loadClubs() {
    const select = $("register-club");
    try {
      const clubs = await json("/auth/register/clubs");
      select.replaceChildren(new Option(clubs.length ? "Choose your club" : "No clubs are open yet", ""));
      for (const club of clubs) select.add(new Option(club.name, club.id));
      if (clubs.length === 1) select.selectedIndex = 1;
    } catch {
      select.replaceChildren(new Option("Clubs could not be loaded. Refresh to try again.", ""));
    }
  }

  $("register-gps").addEventListener("click", () => {
    const status = $("register-gps-status");
    if (!navigator.geolocation || !window.isSecureContext) { status.textContent = "Location needs HTTPS and permission. You can skip it; the club can add it."; return; }
    status.textContent = "Getting your location…";
    navigator.geolocation.getCurrentPosition((position) => {
      location.latitude = Number(position.coords.latitude.toFixed(6));
      location.longitude = Number(position.coords.longitude.toFixed(6));
      status.textContent = `Location saved (${location.latitude}, ${location.longitude}, accurate to about ${Math.round(position.coords.accuracy)} m).`;
    }, () => { status.textContent = "Location unavailable or permission denied. You can skip it; the club can add it."; },
    { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 });
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const error = $("register-error");
    error.textContent = "";
    const fields = Object.fromEntries(new FormData(form));
    if (!fields.club_id) { error.textContent = "Choose your club."; return; }
    if (!fields.full_name.trim() || !fields.email.trim() || !fields.loft_name.trim()) { error.textContent = "Fill in your name, email address and loft name."; return; }
    if (fields.password.length < 12) { error.textContent = "Use a password of at least 12 characters."; return; }
    const body = { club_id: fields.club_id, full_name: fields.full_name, email: fields.email, password: fields.password,
      loft_name: fields.loft_name, phone: fields.phone || null, loft_address: fields.loft_address || null,
      message: fields.message || null, latitude: location.latitude, longitude: location.longitude };
    const button = form.querySelector("button[type=submit]");
    button.disabled = true;
    try {
      const reply = await json("/auth/register", { method: "POST", body: JSON.stringify(body) });
      const club = $("register-club").selectedOptions[0]?.textContent || "your club";
      form.reset();
      $("register-done-text").textContent = `${reply.message} Club: ${club}.`;
      $("register-card").hidden = true;
      $("register-done").hidden = false;
      $("register-done").focus();
    } catch (failure) {
      error.textContent = failure instanceof TypeError ? "Connection failed. Check your internet and try again." : failure.message;
    } finally {
      button.disabled = false;
    }
  });

  loadClubs();
})();
