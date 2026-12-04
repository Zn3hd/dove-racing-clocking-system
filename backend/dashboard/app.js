"use strict";

// Tokens live only in memory. Refreshing or closing the page signs out.
const $ = (selector) => document.querySelector(selector);
const state = { token: null, club: null, people: [], lofts: [], editing: null, timer: null, expiryTimer: null,
  controller: new AbortController(), loading: false, loadError: false };

let noticeTimer = null;
function message(text, failure = false) {
  $("#notice").textContent = text;
  $("#notice").classList.toggle("failure", failure);
  $("#notice").classList.toggle("success", Boolean(text) && !failure);
  $("#notice").hidden = !text;
  // Confirmations fade after a few seconds; problems stay until the next action.
  clearTimeout(noticeTimer);
  if (text && !failure) noticeTimer = setTimeout(() => { if ($("#notice").textContent === text) $("#notice").hidden = true; }, 6000);
}

function signOut(reason = "") {
  window.Readers?.clear();
  window.JoinRequests?.clear();
  messagesPanel?.clear();
  window.Operations?.clear();
  locationDraft.request += 1;
  Object.assign(locationDraft, { userId: null, loft: null, source: "manual", accuracy: null,
    capturedAt: null, changed: false, pending: false });
  $("#location-member").textContent = "";
  $("#gps-status").textContent = "";
  stopLive();
  live.raceId = "";
  resetLive("Select a race to see its arrivals.");
  state.controller.abort();
  state.controller = new AbortController();
  clearTimeout(state.timer);
  clearTimeout(state.expiryTimer);
  Object.assign(state, { token: null, club: null, people: [], lofts: [], editing: null,
    loading: false, loadError: false });
  document.querySelectorAll("dialog").forEach((dialog) => {
    dialog.close();
    dialog.querySelector("form")?.reset();
  });
  $("#workspace").hidden = true;
  $("#login-screen").hidden = false;
  $("#member-rows").replaceChildren();
  $("#account-name").textContent = "";
  $("#login-form").reset();
  $("#login-error").textContent = reason;
  $("#login-form input").focus();
}

function errorText(data, status) {
  if (typeof data.detail === "string") return data.detail;
  if (Array.isArray(data.detail)) return data.detail.map((item) =>
    `${item.loc.filter((part) => part !== "body").join(" · ")}: ${item.msg}`).join("\n");
  return window.HumanError && status ? HumanError.forStatus(status) : "The request could not be completed. Please try again.";
}

async function api(path, options = {}) {
  const token = state.token;
  const response = await fetch(path, {
    ...options, credentials: "omit", cache: "no-store", signal: state.controller.signal,
    headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
  });
  let data = {};
  try { data = await response.json(); } catch { /* HTTP status still determines failure. */ }
  if (token && token !== state.token) throw new DOMException("Session changed", "AbortError");
  if (response.status === 401 && token && path !== "/auth/change-password") {
    signOut("Your session has expired. Please sign in again.");
    throw new DOMException("Session expired", "AbortError");
  }
  if (!response.ok) throw new Error(errorText(data, response.status));
  return data;
}

function post(path, data, method = "POST") {
  return api(path, { method, body: JSON.stringify(data) });
}

// Renew the in-memory token before it expires so a long race stays signed in.
// The server caps the whole session at 12 hours from the password sign-in.
const SESSION_RENEW_LEAD_SECONDS = 300;
const SESSION_RETRY_SECONDS = 30;

function scheduleSession(expiresInSeconds) {
  clearTimeout(state.timer);
  clearTimeout(state.expiryTimer);
  const expiresAt = Date.now() + expiresInSeconds * 1000;
  state.expiryTimer = setTimeout(() => signOut("Your session has expired. Please sign in again."),
    expiresInSeconds * 1000);
  const renewIn = Math.max(SESSION_RETRY_SECONDS, expiresInSeconds - SESSION_RENEW_LEAD_SECONDS);
  state.timer = setTimeout(() => renewSession(expiresAt), renewIn * 1000);
}

async function renewSession(expiresAt) {
  const token = state.token;
  if (!token) return;
  try {
    const credentials = await post("/auth/refresh", {});
    if (state.token !== token) return;
    state.token = credentials.access_token;
    scheduleSession(credentials.expires_in);
  } catch (error) {
    // A 401 already signed out inside api(). Network failures retry until expiry.
    if (error.name === "AbortError" || state.token !== token) return;
    const remaining = (expiresAt - Date.now()) / 1000;
    if (remaining > SESSION_RETRY_SECONDS) {
      state.timer = setTimeout(() => renewSession(expiresAt), SESSION_RETRY_SECONDS * 1000);
    }
  }
}

function formValues(form) { return Object.fromEntries(new FormData(form)); }

function openDialog(id) {
  const dialog = $(id);
  dialog.querySelector("form").reset();
  dialog.querySelector(".form-error").textContent = "";
  dialog.showModal();
}

document.querySelectorAll(".close-dialog").forEach((button) => {
  button.addEventListener("click", () => {
    const dialog = button.closest("dialog");
    dialog.close();
    dialog.querySelector("form").reset();
  });
});
document.querySelectorAll("dialog").forEach((dialog) => {
  dialog.addEventListener("close", () => dialog.querySelector("form").reset());
});

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function renderPeople() {
  const query = $("#search").value.trim().toLocaleLowerCase();
  const role = $("#role-filter").value;
  const people = state.people.filter((person) =>
    (role === "all" || person.role_code === role) &&
    [person.full_name, person.email, person.phone].some((value) =>
      String(value || "").toLocaleLowerCase().includes(query)));
  const body = $("#member-rows");
  body.replaceChildren();
  for (const person of people) {
    const row = element("tr");
    const personCell = element("td");
    const personWrap = element("div", "person-cell");
    const initials = person.full_name.trim().split(/\s+/).slice(0, 2).map((name) => name[0]).join("").toUpperCase();
    const avatar = element("span", "avatar", initials || "?");
    avatar.setAttribute("aria-hidden", "true");
    const identity = element("div");
    identity.append(element("span", "person-name", person.full_name), element("span", "person-email", person.email));
    personWrap.append(avatar, identity);
    personCell.append(personWrap);
    const roleCell = element("td");
    roleCell.append(element("span", `badge ${person.role_code === "guest" ? "guest" : ""}`, person.role_code));
    const statusCell = element("td");
    statusCell.append(element("span", `status ${person.status === "active" ? "active" : ""}`, person.status));
    const actions = element("td");
    const edit = element("button", "edit-button", "Edit");
    edit.type = "button";
    edit.setAttribute("aria-label", `Edit ${person.full_name}`);
    edit.addEventListener("click", () => {
      state.editing = person.id;
      openDialog("#edit-dialog");
      $("#edit-form").elements.namedItem("full_name").value = person.full_name;
      $("#edit-form").elements.namedItem("phone").value = person.phone || "";
    });
    const loft = state.lofts.find((item) => item.user_id === person.id);
    const gps = element("td", "gps-cell");
    gps.append(element("span", "person-name", loft ? `${Number(loft.latitude).toFixed(6)}, ${Number(loft.longitude).toFixed(6)}` : "Not recorded"));
    if (loft?.address) gps.append(element("span", "person-email loft-address", loft.address));
    if (loft) gps.append(element("span", "person-email", `${loft.verified_at ? "Verified" : "Unverified"} / ${loft.coordinate_source.replaceAll("_", " ")}`));
    const locationButton = element("button", "edit-button location-action", "GPS");
    locationButton.type = "button";
    locationButton.setAttribute("aria-label", `Manage loft location for ${person.full_name}`);
    locationButton.addEventListener("click", () => openLocation(person, loft));
    actions.append(edit, locationButton);
    const cells = [personCell, roleCell, element("td", "", person.phone || "—"), gps, statusCell, actions];
    const labels = ["Participant", "Role", "Phone", "Loft location", "Status", "Actions"];
    row.setAttribute("role", "row");
    cells.forEach((cell, index) => {
      cell.dataset.label = labels[index];
      cell.setAttribute("role", "cell");
    });
    const actionWrap = element("div", "member-actions");
    actionWrap.append(...actions.childNodes);
    actions.append(actionWrap);
    row.append(...cells);
    body.append(row);
  }
  $("#directory-count").textContent = String(state.people.length);
  $("#stat-total").textContent = state.loading || state.loadError ? "—" : String(state.people.length);
  for (const [key, kind] of [["members", "member"], ["guests", "guest"]]) {
    $(`#stat-${key}`).textContent = state.loading || state.loadError ? "—" : String(state.people.filter(
      (person) => person.role_code === kind && person.status === "active").length);
  }
  $("#directory-state").hidden = people.length > 0;
  $("#directory-state").textContent = state.loading ? "Loading your club…" : state.loadError ?
    "We couldn't load the directory. Select Refresh to try again." : !state.club ?
    "Create or join a club to manage participants." : state.people.length === 0 ?
    "Your directory is ready. Add your first member or link an existing account." : "No participants match your search.";
  $("#visible-count").textContent = state.loading ? "Loading…" : state.loadError ? "Directory unavailable" :
    `${people.length} of ${state.people.length} participants${state.people.length === 1000 ? " · First 1,000 records" : ""}`;
}

async function loadClub() {
  state.loading = true;
  state.loadError = false;
  state.people = [];
  state.lofts = [];
  $("#refresh-button").disabled = true;
  $("#add-member-button").disabled = true;
  $("#assign-button").disabled = true;
  renderPeople();
  try {
    const clubs = await api("/clubs");
    state.club = clubs[0] || null;
    $("#sidebar-club").textContent = state.club ? state.club.name : "No club assigned";
    $("#club-description").textContent = state.club ? `${state.club.name} · Manage the people behind every flight.` : "Manage the people behind every flight.";
    $("#club-setup").hidden = Boolean(state.club);
    // Race operations opened before the club arrived skipped its load; load it now.
    if (state.club && !$("#operations-view").hidden) window.Operations?.load();
    if (state.club) window.JoinRequests?.load(state.club.id);
    if (state.club) [state.people, state.lofts] = await Promise.all([
      api(`/participants?club_id=${encodeURIComponent(state.club.id)}`),
      api(`/lofts?club_id=${encodeURIComponent(state.club.id)}`),
    ]);
    $("#add-member-button").disabled = !state.club;
    $("#assign-button").disabled = !state.club;
  } catch (error) {
    if (error.name !== "AbortError") {
      state.loadError = true;
      message(error.message || "Unable to reach the server.", true);
    }
  } finally {
    state.loading = false;
    $("#refresh-button").disabled = false;
    renderPeople();
  }
}

$("#login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const button = form.querySelector("button[type=submit]");
  $("#login-error").textContent = "";
  button.disabled = true;
  try {
    const credentials = await post("/auth/login", formValues(form));
    state.token = credentials.access_token;
    const user = await api("/auth/me");
    if (!["chairman", "president"].includes(user.role)) {
      signOut("This workspace requires a chairman or president account.");
      return;
    }
    state.role = user.role;
    messages()?.refresh();
    scheduleSession(credentials.expires_in);
    form.reset();
    $("#account-name").textContent = user.full_name;
    $("#login-screen").hidden = true;
    $("#workspace").hidden = false;
    showView("members");
    $("#search").value = "";
    $("#role-filter").value = "all";
    message("");
    await loadClub();
  } catch (error) {
    if (error.name !== "AbortError") signOut(error.message || "Unable to reach the server. Please try again.");
  } finally { button.disabled = false; }
});

function bindForm(selector, action) {
  $(selector).addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const button = form.querySelector("button[type=submit]");
    const errorBox = form.querySelector(".form-error");
    errorBox.textContent = "";
    button.disabled = true;
    // Prevent closing and resubmitting while a write is in flight.
    const dialog = form.closest("dialog");
    const stopCancel = (event) => event.preventDefault();
    dialog.addEventListener("cancel", stopCancel);
    form.querySelectorAll(".close-dialog").forEach((item) => { item.disabled = true; });
    try { await action(formValues(form), dialog); }
    catch (error) {
      if (error.name !== "AbortError") errorBox.textContent = error.message || "Unable to reach the server. Please try again.";
    } finally {
      button.disabled = false;
      dialog.removeEventListener("cancel", stopCancel);
      form.querySelectorAll(".close-dialog").forEach((item) => { item.disabled = false; });
    }
  });
}

bindForm("#club-form", async (data, dialog) => {
  await post("/clubs", { name: data.name.trim(), description: data.description.trim() || null });
  dialog.close();
  message("Your racing club has been created.");
  await loadClub();
});
bindForm("#member-form", async (data, dialog) => {
  await post("/participants", { ...data, club_id: state.club.id,
    full_name: data.full_name.trim(), email: data.email.trim(), phone: data.phone.trim() || null });
  dialog.close();
  message("Participant account created and added to your club.");
  await loadClub();
});
bindForm("#assign-form", async (data, dialog) => {
  await post(`/clubs/${state.club.id}/members`, { user_id: data.user_id.trim() });
  dialog.close();
  message("Existing account added to your club.");
  await loadClub();
});
bindForm("#edit-form", async (data, dialog) => {
  await post(`/participants/${state.editing}`, { full_name: data.full_name.trim(), phone: data.phone.trim() || null }, "PUT");
  dialog.close();
  message("Participant details updated.");
  await loadClub();
});
bindForm("#password-form", async (data) => {
  if (data.new_password !== data.confirmation) throw new Error("The new passwords do not match.");
  await post("/auth/change-password", { current_password: data.current_password, new_password: data.new_password });
  signOut("Password changed. Sign in with your new password.");
});
$("#create-club-button").addEventListener("click", () => openDialog("#club-dialog"));
$("#add-member-button").addEventListener("click", () => openDialog("#member-dialog"));
$("#assign-button").addEventListener("click", () => openDialog("#assign-dialog"));
$("#password-button").addEventListener("click", () => openDialog("#password-dialog"));
$("#logout-button").addEventListener("click", () => signOut());
$("#refresh-button").addEventListener("click", () => { message(""); loadClub(); });
$("#search").addEventListener("input", renderPeople);
$("#role-filter").addEventListener("change", renderPeople);

const live = { active: false, timer: null, version: 0, raceId: "" };

function stopLive() {
  live.active = false;
  live.version += 1;
  clearTimeout(live.timer);
}

function showView(view) {
  window.Readers?.stop();
  stopLive();
  $("#members-view").hidden = view !== "members";
  $("#live-view").hidden = view !== "live";
  $("#operations-view").hidden = view !== "operations";
  for (const name of ["members", "live", "operations"]) {
    $(`#${name}-nav`).classList.toggle("selected", name === view);
    if (name === view) $(`#${name}-nav`).setAttribute("aria-current", "page");
    else $(`#${name}-nav`).removeAttribute("aria-current");
  }
  $(".crumb").textContent = view === "live" ? "/ Live race" : view === "operations" ? "/ Race operations" : "/ Members";
  window.scrollTo(0, 0);
  if (view === "live") { live.active = true; loadRaces(); }
  if (view === 'operations') window.Operations.load();
  if (view === "members" && state.club) window.JoinRequests?.load(state.club.id);
}

let insightSnapshot = null;
function renderInsights(data) {
  insightSnapshot = data;
  const raceOption = $("#live-race").selectedOptions[0];
  $("#telemetry-race").textContent = raceOption?.value ? raceOption.textContent : "Select a race";
  $("#telemetry-status").textContent = data.race_status || "—";
  $("#telemetry-release").textContent = data.release_at ? PHTime.dateTimeSeconds(data.release_at) : "Not released";
  $("#telemetry-entries").textContent = String(data.registered_entries);
  const remaining = Math.max(0, data.registered_entries - data.arrived_entries);
  $("#telemetry-progress").textContent = data.arrived_entries + " / " + remaining;
  const percent = data.registered_entries > 0 ? Math.min(100, 100 * data.arrived_entries / data.registered_entries) : 0;
  $("#telemetry-progress-bar").style.width = percent.toFixed(1) + "%";
  $("#telemetry-percent").textContent = percent.toFixed(1) + "% arrived";
  const mode = $("#insight-leader-mode").value;
  const qualified = data.entries.filter(row => row.rank != null && Number.isFinite(Number(row.display_speed)));
  let leaders;
  if (mode === "owner" || mode === "loft") {
    const groups = new Map();
    for (const row of qualified) {
      const key = mode === "loft" ? String(row.loft_id) : (row.owner_name || "Unknown owner");
      const name = mode === "loft" ? (row.loft_name || "Unnamed loft") : (row.owner_name || "Unknown owner");
      const current = groups.get(key) || { name, count: 0, sum: 0 };
      current.count += 1;
      current.sum += Number(row.display_speed);
      groups.set(key, current);
    }
    leaders = [...groups.values()].map(g => ({ name: g.name, count: g.count, speed: g.sum / g.count }))
      .sort((a, b) => b.speed - a.speed).slice(0, 5);
  } else {
    leaders = qualified.map(row => ({ name: row.official_ring_number, count: null, speed: Number(row.display_speed) }))
      .sort((a, b) => b.speed - a.speed).slice(0, 5);
  }
  const list = $("#insight-leaders");
  list.replaceChildren();
  if (!leaders.length) {
    list.append(element("li", "insight-empty", "No qualifying results yet."));
    return;
  }
  for (const item of leaders) {
    const li = element("li");
    const identity = element("span", "insight-name", item.name);
    if (item.count !== null) identity.append(element("small", "", item.count + " qualifying pigeon(s)"));
    const speed = element("strong", "insight-speed", item.speed.toFixed(2) + " " + data.speed_unit);
    li.append(identity, speed);
    list.append(li);
  }
}
$("#insight-leader-mode").addEventListener("change", () => { if (insightSnapshot) renderInsights(insightSnapshot); });
let raceMapView = null, raceCountdown = null, raceFeed = null, messagesPanel = null;
const feedCall = (method, path, body) => method === "GET" ? api(path) : post(path, body, method);
const feedRaw = async (path, options = {}) => { const r = await fetch(path, { ...options, cache: "no-store", credentials: "omit", headers: { ...(options.headers || {}), Authorization: `Bearer ${state.token}` } }); if (!r.ok) { let d = (window.HumanError ? HumanError.forStatus(r.status) : "Request failed (" + r.status + ")"); try { const b = await r.clone().json(); if (typeof b.detail === "string") d = b.detail; } catch {} throw new Error(d); } return r; };
function feed() {
  if (!raceFeed && window.FeedMessages) raceFeed = new window.FeedMessages.RaceFeed($("#race-feed"), feedCall, feedRaw);
  return raceFeed;
}
function messages() {
  if (!messagesPanel && window.FeedMessages) messagesPanel = new window.FeedMessages.Chat(feedCall);
  return messagesPanel;
}
function countdown() {
  if (!raceCountdown && window.RaceSchedule) raceCountdown = new window.RaceSchedule.Countdown($("#race-countdown"));
  return raceCountdown;
}
function raceMap() {
  if (!raceMapView && window.RaceMap) raceMapView = window.RaceMap.create($("#race-map"), { token: () => state.token });
  return raceMapView;
}
function resetLive(text) {
  window.CommandCenter?.reset();
  raceMapView?.clear();
  raceCountdown?.clear();
  raceFeed?.clear();
  $("#race-schedule-notice").replaceChildren();
  insightSnapshot = null;
  $("#telemetry-race").textContent = "Select a race";
  $("#telemetry-status").textContent = "—";
  $("#telemetry-release").textContent = "—";
  $("#telemetry-entries").textContent = "—";
  $("#telemetry-progress").textContent = "—";
  $("#telemetry-progress-bar").style.width = "0%";
  $("#telemetry-percent").textContent = "—";
  $("#insight-leaders").replaceChildren(element("li", "insight-empty", "No qualifying results yet."));
  $("#live-rows").replaceChildren();
  $("#validation-rows").replaceChildren();
  $("#validation-summary").textContent = "Select a race to inspect clocking evidence.";
  $("#validation-empty").hidden = false;
  $("#validation-empty").textContent = "No validation data loaded.";
  $("#live-state").textContent = text;
  $("#live-state").hidden = false;
  $("#race-hero-title").textContent = "Select a race to begin";
  $("#race-hero-subtitle").textContent = "Waiting for race details";
  $("#race-in-transit").textContent = "—";
  $("#race-arrived-percent").textContent = "Eligible arrivals";
  $("#race-top-speed").textContent = "—";
  $("#race-speed-unit").textContent = "Observed · provisional";
  $("#race-participants").textContent = "—";
  $("#live-total").textContent = "—";
  $("#live-arrived").textContent = "—";
  $("#live-status").textContent = "No race";
  $("#live-release").textContent = "Release not loaded";
  $("#live-updated").textContent = "Waiting for a race";
  $("#live-updated").classList.add("is-idle");
}

async function loadRaces() {
  const version = ++live.version;
  clearTimeout(live.timer);
  resetLive("Loading races...");
  $("#reload-races").disabled = true;
  $("#live-feed-state").textContent = "Loading races...";
  try {
    const races = await api("/races");
    if (!live.active || version !== live.version) return;
    const selector = $("#live-race");
    selector.replaceChildren(element("option", "", "Select a race"));
    selector.firstChild.value = "";
    for (const race of races) {
      const option = element("option", "", `${race.name} (${race.status})`);
      option.value = race.id;
      selector.append(option);
    }
    live.raceId = races.some((race) => race.id === live.raceId) ? live.raceId :
      (races.find((race) => race.status === "active")?.id || "");
    selector.value = live.raceId;
    if (live.raceId) await pollLive(version);
    else {
      resetLive(races.length ? "Select a race to see its arrivals." : "No races yet. Create one in Race operations → New race.");
      $("#live-feed-state").textContent = "No race selected";
    }
  } catch (error) {
    if (error.name !== "AbortError" && version === live.version) {
      resetLive("Unable to load races. Select Reload races to retry.");
      $("#live-feed-state").textContent = error.message;
    }
  } finally { $("#reload-races").disabled = false; }
}

function renderLive(data) {
  const raceLabel = $("#live-race").selectedOptions[0]?.textContent || data.race_name || "Selected race";
  $("#race-hero-title").textContent = data.race_name || raceLabel;
  $("#race-hero-subtitle").textContent = data.release_at
    ? "Released " + new Date(data.release_at).toLocaleString("en-PH", {timeZone:"Asia/Manila",month:"short",day:"numeric",hour:"2-digit",minute:"2-digit",hour12:false}) + " PHT · " + (data.official ? "Official" : "Provisional clocking")
    : "Not released · waiting for eligible arrivals";
  const remaining = Math.max(0, Number(data.registered_entries) - Number(data.arrived_entries));
  const percentage = data.registered_entries ? 100 * data.arrived_entries / data.registered_entries : 0;
  $("#race-in-transit").textContent = String(remaining);
  $("#race-arrived-percent").textContent = percentage.toFixed(1) + "% of registered pigeons";
  const observed = data.entries.filter(row => row.capture_mode !== "simulated" && row.rank !== null).map(row => Number(row.display_speed)).filter(Number.isFinite);
  $("#race-top-speed").textContent = observed.length ? Math.max(...observed).toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2}) : "—";
  $("#race-speed-unit").textContent = (data.speed_unit || "m/min");
  $("#race-participants").textContent = data.active_participants == null ? "—" : String(data.active_participants);
  renderInsights(data);
  $("#validation-summary").textContent = `${data.suspicious_events} flagged · ${data.repeat_scans} repeat scans · ${data.simulated_events} simulated · Maximum ${data.maximum_speed_mpm} m/min`;
  const flaggedBody = $("#validation-rows");
  flaggedBody.replaceChildren();
  for (const item of data.flagged_events) {
    const tr = element("tr");
    const flags = element("td");
    for (const flag of item.blocking_flags) flags.append(element("div", "validation-flag", flag.replaceAll("_", " ")));
    tr.append(element("td", "person-name", item.official_ring_number), flags,
      element("td", "", item.speed_mpm === null ? "Not calculable" : `${Number(item.speed_mpm).toFixed(2)} m/min`),
      element("td", "", PHTime.dateTimeSeconds(item.received_at)));
    flaggedBody.append(tr);
  }
  $("#validation-empty").hidden = data.flagged_events.length > 0;
  $("#validation-empty").textContent = "No blocking flags detected. This does not certify official timing.";
  $("#live-total").textContent = String(data.registered_entries);
  $("#live-arrived").textContent = String(data.arrived_entries);
  $("#live-status").textContent = data.race_status;
  $("#live-release").textContent = "Registered race entries";
  $("#live-updated").textContent = `Updated ${PHTime.clock(data.updated_at)}`;
  $("#live-updated").classList.remove("is-idle");
  const body = $("#live-rows");
  const previous = new Map([...body.children].map(row => [row.dataset.entryKey, row]));
  const hadRows = previous.size > 0;
  const scroll = body.closest('.table-wrap');
  const scrollTop = scroll.scrollTop, scrollLeft = scroll.scrollLeft;
  for (const row of data.entries) {
    const tr = element("tr", row.capture_mode === "simulated" ? "simulated-row" : "");
    const rank = element("td");
    rank.append(element("span", "person-name", row.rank === null ? (row.qualifying_status === "below_minimum" ? "Too slow to rank" : "Unranked") : `${row.capture_mode === "simulated" ? "Test " : ""}#${row.rank}`),
      element("span", "person-email", row.leaderboard));
    const bird = element("td");
    bird.append(element("span", "person-name", row.official_ring_number), element("span", "person-email", row.owner_name));
    const arrival = element("td");
    arrival.append(element("span", "person-name", `Arrival #${row.arrival_order}`),
      element("span", "person-email", new Date(row.arrival_at).toLocaleTimeString("en-PH", {timeZone:"Asia/Manila",hour12:false}) + " PHT"));
    arrival.title = new Date(row.arrival_at).toLocaleString("en-PH", {timeZone:"Asia/Manila"}) + " PHT";
    const evidence = element("td");
    const capture = row.capture_mode === "simulated" ? "Simulated" : row.capture_mode === "automatic" ? "Auto reader" : row.capture_mode === "operator" ? "Operator scan" : row.capture_mode === "manual" ? "Manual" : "Unknown capture";
    const badges = element("div", "evidence-labels");
    badges.append(element("span", `evidence-badge ${row.capture_mode === "simulated" ? "evidence-simulated" : "evidence-provisional"}`, capture),
      element("span", `evidence-badge ${row.reviewed ? "evidence-reviewed" : "evidence-pending"}`, row.reviewed ? "Reviewed" : "Needs review"));
    evidence.append(badges, element("span", "person-email", `${row.clocking_method}${row.offline_buffered ? ", uploaded after reconnect" : ""}`));
    tr.append(rank, bird, arrival, element("td", "", `${(row.distance_meters / 1000).toFixed(3)} km`),
      element("td", "", `${row.display_speed.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${data.speed_unit}`), evidence);
    tr.setAttribute("role", "row");
    ["Rank / group", "Pigeon / owner", "Arrival order / time", "Distance", "Speed", "Evidence"].forEach((label, index) => {
      tr.children[index].dataset.label = label;
      tr.children[index].setAttribute("role", "cell");
    });
    const key = String(row.entry_id);
    tr.dataset.entryKey = key;
    if (row.capture_mode !== 'simulated' && row.rank >= 1 && row.rank <= 3) tr.classList.add('podium-' + row.rank);
    const old = previous.get(key);
    if (old) {
      previous.delete(key);
      if (old.innerHTML !== tr.innerHTML) old.replaceChildren(...tr.childNodes);
      const fresh = Date.now() - Number(old.dataset.firstSeen || 0) < 8000;
      old.className = tr.className + (fresh ? ' recent-arrival' : '');
      body.append(old);
    } else {
      if (hadRows) { tr.dataset.firstSeen = String(Date.now()); tr.classList.add('recent-arrival'); }
      body.append(tr);
    }
  }
  for (const old of previous.values()) old.remove();
  scroll.scrollTop = scrollTop; scroll.scrollLeft = scrollLeft;
  $("#live-state").hidden = data.entries.length > 0;
  $("#live-state").textContent = data.release_at ? "Waiting for eligible arrivals. Unreviewed operator/manual scans are excluded." : "This race has not been released.";
  window.CommandCenter?.update(data);
  raceMap()?.update(live.raceId);
  feed()?.show(live.raceId);
  countdown()?.set(data.schedule);
  const notice = window.RaceSchedule?.latestNotice(data.schedule);
  $("#race-schedule-notice").replaceChildren(...(notice ? [notice] : []));
  $("#live-feed-state").textContent = data.possibly_truncated ? "Showing the first 1,000 eligible entries" : "Connected · refreshes every 3 seconds";
}

async function pollLive(version = live.version) {
  if (!live.active || !live.raceId || !state.token || version !== live.version) return;
  try {
    const data = await api(`/races/${encodeURIComponent(live.raceId)}/live`);
    if (live.active && version === live.version) renderLive(data);
  } catch (error) {
    if (error.name !== "AbortError" && version === live.version) {
      // Keep last received rows visible but explicitly mark them stale.
      window.CommandCenter?.connection(false);
      $("#live-feed-state").textContent = `Not synchronized · showing last received data. ${error.message}`;
    }
  } finally {
    if (live.active && state.token && version === live.version) live.timer = setTimeout(() => pollLive(version), 3000);
  }
}

$("#review-arrival-evidence").addEventListener("click", () => window.Operations.review(live.raceId));
$("#members-nav").addEventListener("click", () => showView("members"));
$("#live-nav").addEventListener("click", () => showView("live"));
$("#reload-races").addEventListener("click", loadRaces);
$("#live-race").addEventListener("change", () => {
  clearTimeout(live.timer);
  live.version += 1;
  live.raceId = $("#live-race").value;
  resetLive(live.raceId ? "Loading arrivals..." : "Select a race to see its arrivals.");
  $("#live-feed-state").textContent = live.raceId ? "Connecting..." : "No race selected";
  pollLive();
});

const locationDraft = { request: 0, userId: null, loft: null, source: "manual",
  accuracy: null, capturedAt: null, changed: false, pending: false };

function updateLocationControls() {
  $("#verify-location").disabled = locationDraft.pending || locationDraft.changed ||
    !locationDraft.loft || Boolean(locationDraft.loft.verified_at) || locationDraft.source === "town_reference";
  $("#location-form button[type=submit]").disabled = locationDraft.pending;
}

function openLocation(person, loft) {
  openDialog("#location-dialog");
  locationDraft.request += 1;
  Object.assign(locationDraft, { userId: person.id, loft: loft || null, changed: false, pending: false,
    source: loft?.coordinate_source || "manual", accuracy: loft?.gps_accuracy_m ?? null,
    capturedAt: loft?.gps_captured_at || null });
  const form = $("#location-form");
  form.elements.namedItem("name").value = loft?.name || `${person.full_name}'s loft`;
  form.elements.namedItem("address").value = loft?.address || "";
  form.elements.namedItem("latitude").value = loft ? Number(loft.latitude).toFixed(7) : "";
  form.elements.namedItem("longitude").value = loft ? Number(loft.longitude).toFixed(7) : "";
  $("#location-member").textContent = person.full_name;
  $("#capture-gps").disabled = false;
  $("#gps-status").textContent = loft ? `Saved source: ${locationDraft.source.replaceAll("_", " ")}${locationDraft.accuracy !== null ? ` / reported accuracy ${Number(locationDraft.accuracy).toFixed(1)} m` : ""}.` : "Enter exact loft coordinates or capture them at the loft.";
  $("#loft-verification").hidden = !loft;
  $("#location-verification-status").textContent = loft?.verified_at ? "This saved loft location is verified. Changing it clears verification." : "Saved location is unverified. Check it independently before verifying.";
  updateLocationControls();
}

$("#location-dialog").addEventListener("close", () => { locationDraft.request += 1; locationDraft.pending = false; });
$("#location-form").addEventListener("input", (event) => {
  if (event.target.id === "location-confirmed") return;
  locationDraft.changed = true;
  if (["latitude", "longitude"].includes(event.target.name)) {
    locationDraft.request += 1;
    Object.assign(locationDraft, { source: "manual", accuracy: null, capturedAt: null, pending: false });
    $("#capture-gps").disabled = false;
    $("#gps-status").textContent = "Manual coordinates. Save and independently verify the exact loft location.";
  }
  updateLocationControls();
});
$("#sison-example").addEventListener("click", () => {
  locationDraft.request += 1;
  Object.assign(locationDraft, { source: "town_reference", accuracy: null, capturedAt: null, changed: true, pending: false });
  const form = $("#location-form");
  form.elements.namedItem("latitude").value = "9.6588000";
  form.elements.namedItem("longitude").value = "125.5286000";
  form.elements.namedItem("address").value = "Sison, Surigao del Norte, Philippines (town reference)";
  $("#capture-gps").disabled = false;
  $("#gps-status").textContent = "Sison municipal reference only. This is approximate and cannot verify a racing loft.";
  updateLocationControls();
});
$("#capture-gps").addEventListener("click", () => {
  if (!window.isSecureContext || !navigator.geolocation) {
    $("#gps-status").textContent = "Device location is unavailable. Use HTTPS and a location-enabled browser, or enter exact coordinates manually.";
    return;
  }
  const request = ++locationDraft.request;
  const token = state.token;
  locationDraft.pending = true;
  $("#capture-gps").disabled = true;
  $("#gps-status").textContent = "Requesting this device's location. Allow location access only if you are at the member's loft.";
  updateLocationControls();
  const current = () => request === locationDraft.request && state.token === token && $("#location-dialog").open;
  navigator.geolocation.getCurrentPosition((position) => {
    if (!current()) return;
    const form = $("#location-form");
    form.elements.namedItem("latitude").value = position.coords.latitude.toFixed(7);
    form.elements.namedItem("longitude").value = position.coords.longitude.toFixed(7);
    Object.assign(locationDraft, { source: "browser_gps", accuracy: position.coords.accuracy,
      capturedAt: new Date(position.timestamp).toISOString(), changed: true, pending: false });
    $("#gps-status").textContent = `Device location captured. Reported accuracy: ${position.coords.accuracy.toFixed(1)} m. Check the location, then save; this does not automatically verify the loft.`;
    $("#capture-gps").disabled = false;
    updateLocationControls();
  }, (error) => {
    if (!current()) return;
    locationDraft.pending = false;
    $("#capture-gps").disabled = false;
    $("#gps-status").textContent = error.code === 1 ? "Location permission denied. Enter exact coordinates manually or enable permission and retry." : "Unable to get a location fix. Try outdoors at the loft, or enter exact coordinates manually.";
    updateLocationControls();
  }, { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 });
});

bindForm("#location-form", async (data, dialog) => {
  if (locationDraft.pending) throw new Error("Wait for location capture to finish.");
  const payload = { name: data.name.trim(), address: data.address.trim() || null, latitude: Number(data.latitude), longitude: Number(data.longitude),
    coordinate_source: locationDraft.source, gps_accuracy_m: locationDraft.accuracy,
    gps_captured_at: locationDraft.capturedAt };
  if (locationDraft.loft) await post(`/lofts/${locationDraft.loft.id}`, payload, "PUT");
  else await post("/lofts", { ...payload, user_id: locationDraft.userId });
  dialog.close();
  message("Loft location saved. Reopen GPS to verify it after independently checking the exact location.");
  await loadClub();
});

$("#verify-location").addEventListener("click", async () => {
  const form = $("#location-form");
  const error = form.querySelector(".form-error");
  error.textContent = "";
  if (!locationDraft.loft || locationDraft.changed || locationDraft.pending) {
    error.textContent = "Save the location first, then reopen it to verify.";
    return;
  }
  if (!$("#location-confirmed").checked) {
    error.textContent = "Confirm that you independently checked the saved coordinates at the loft.";
    return;
  }
  const controls = [...form.querySelectorAll("input,button")];
  const disabled = controls.map((control) => control.disabled);
  controls.forEach((control) => { control.disabled = true; });
  const stopCancel = (event) => event.preventDefault();
  $("#location-dialog").addEventListener("cancel", stopCancel);
  try {
    await post(`/lofts/${locationDraft.loft.id}/verify`, {});
    $("#location-dialog").close();
    message("Loft location verified. It can now be used for pigeon and race registration.");
    await loadClub();
  } catch (problem) {
    if (problem.name !== "AbortError") error.textContent = problem.message;
  } finally {
    controls.forEach((control, index) => { control.disabled = disabled[index]; });
    $("#location-dialog").removeEventListener("cancel", stopCancel);
  }
});

// An approved join request becomes a member: refresh the directory.
document.addEventListener("join-request-approved", () => { if (state.token) loadClub(); });
