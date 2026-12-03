"use strict";
const $ = (id) => document.getElementById(id);
let quickScanPanel = null, raceMapView = null, memberCountdown = null, directorPanel = null, registrationPanel = null, raceFeed = null, messagesPanel = null;
const feedCall = (method, path, body) => request(path, { method, ...(body !== undefined ? { body: JSON.stringify(body) } : {}) });
const feedRaw = async (path, options = {}) => { const r = await fetch(path, { ...options, cache: "no-store", credentials: "omit", headers: { ...(options.headers || {}), Authorization: "Bearer " + token } }); if (!r.ok) { let d = (window.HumanError ? HumanError.forStatus(r.status) : "Request failed (" + r.status + ")"); try { const b = await r.clone().json(); if (typeof b.detail === "string") d = b.detail; } catch {} throw new Error(d); } return r; };
const feed = () => raceFeed || (window.FeedMessages ? (raceFeed = new window.FeedMessages.RaceFeed($("race-feed"), feedCall, feedRaw)) : null);
const quickScan = () => quickScanPanel || (window.QuickScan && window.QRClocking ? (quickScanPanel = new window.QuickScan($("quick-scan"), feedCall, $("workspace"))) : null);
const messages = () => messagesPanel || (window.FeedMessages ? (messagesPanel = new window.FeedMessages.Chat(feedCall)) : null);
const registration = () => registrationPanel || (window.Registration ? (registrationPanel = window.Registration.create($("registration"),
  (method, path, body) => request(path, { method, ...(body !== undefined ? { body: JSON.stringify(body) } : {}) }))) : null);
const countdown = () => memberCountdown || (window.RaceSchedule ? (memberCountdown = new window.RaceSchedule.Countdown($("member-countdown"))) : null);
const director = () => directorPanel || (window.RaceSchedule ? (directorPanel = new window.RaceSchedule.DirectorPanel($("director-panel"), request)) : null);
const raceMap = () => raceMapView || (window.RaceMap ? (raceMapView = window.RaceMap.create($("race-map"), { token: () => token, showPodium: false })) : null);
let token = null, timer = null, renewTimer = null, busy = false, generation = 0, selectedRace = "", refreshPending = false;
function clearSession(message = "") {
  generation += 1; token = null; refreshPending = false; clearTimeout(timer); timer = null;
  clearTimeout(renewTimer); renewTimer = null;
  $("workspace").hidden = true; $("login-panel").hidden = false;
  $("signout").hidden = true; $("login-error").textContent = message;
  $("login-form").reset(); selectedRace = "";
  raceMapView?.clear(); memberCountdown?.clear(); directorPanel?.clear(); registrationPanel?.clear(); quickScanPanel?.clear(); if (quickScanPanel) quickScanPanel.ready = false; raceFeed?.clear(); messagesPanel?.clear();
  $("member-schedule-notice").replaceChildren();
  for (const id of ["welcome","pigeons","entries","standings-race","arrival-order","speed-ranking"])
    $(id).replaceChildren();
  for (const id of ["pigeon-count","active-count","scan-count","member-arrived","member-transit",
    "member-top-speed","member-participants","member-race-name","member-race-release",
    "member-arrived-pct","member-speed-unit","standings-status","sync-status",
    "leader-arrived","leader-qualified","leader-fastest","leader-unit"]) $(id).textContent = "";
}
async function request(path, options = {}) {
  const requestToken = token, requestGeneration = generation;
  const response = await fetch(path, { ...options, cache:"no-store", credentials:"omit",
    headers:{"Content-Type":"application/json", ...(token ? {Authorization:"Bearer " + token}: {})} });
  const data = await response.json().catch(() => ({}));
  if (requestToken !== token || requestGeneration !== generation)
    throw new DOMException("Session changed", "AbortError");
  if (!response.ok) {
    if (response.status === 401 && token) clearSession("Session expired. Please sign in again.");
    throw new Error(typeof data.detail === "string" ? data.detail : (window.HumanError ? HumanError.forStatus(response.status) : "Request failed (" + response.status + ")"));
  }
  return data;
}
// Renew the in-memory token five minutes before expiry; the server caps sessions at 12 hours.
function scheduleRenewal(expiresInSeconds) {
  clearTimeout(renewTimer);
  renewTimer = setTimeout(async () => {
    const current = token;
    try {
      const auth = await request("/auth/refresh", { method: "POST", body: "{}" });
      if (token === current) { token = auth.access_token; scheduleRenewal(auth.expires_in); }
    } catch (err) {
      // 401 already cleared the session; transient failures retry shortly.
      if (token === current && err.name !== "AbortError") scheduleRenewal(330);
    }
  }, Math.max(30, expiresInSeconds - 300) * 1000);
}
function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = String(text);
  if (className) node.className = className;
  return node;
}
function item(title, lines) {
  const card = element("article", undefined, "item");
  card.append(element("h3", title));
  for (const [label, value] of lines) card.append(element("p", label + ": " + value));
  return card;
}
const avatarUrls = new Map();
function avatar(e) {
  const node = element("span", String(e.owner_name || "?").trim().split(/\s+/).slice(0, 2).map(w => w[0]).join("").toUpperCase(), "leader-avatar");
  if (e.loft_has_photo && e.loft_id) loftPhoto(e.loft_id, node);
  return node;
}
function loftPhoto(loftId, holder) {
  if (!avatarUrls.has(loftId)) avatarUrls.set(loftId, feedRaw("/lofts/" + encodeURIComponent(loftId) + "/photo")
    .then(r => r.blob()).then(b => URL.createObjectURL(b)).catch(() => null));
  avatarUrls.get(loftId).then(url => { if (url) { const img = document.createElement("img"); img.src = url; img.alt = ""; holder.replaceChildren(img); } });
}
function leaderboardRow(e, position, unit, ranked = false, leaderSpeed = null) {
  const row = element("article", undefined, "leader-row" + (e.mine ? " is-mine" : ""));
  if (ranked && e.capture_mode !== "simulated" && e.rank >= 1 && e.rank <= 3) row.classList.add("podium-" + e.rank);
  const head = element("button", undefined, "leader-main");
  head.type = "button";
  head.setAttribute("aria-expanded", "false");
  const number = element("span", (ranked && e.capture_mode === "simulated" ? "Test " : "") + String(position), "leader-position");
  const identity = element("span", undefined, "leader-identity");
  identity.append(element("strong", (e.owner_name || "Member") + (e.mine ? " (you)" : "")),
    element("small", [e.official_ring_number, e.loft_name, new Date(e.arrival_at).toLocaleTimeString("en-PH", { timeZone: "Asia/Manila", hour12: false })].filter(Boolean).join(" · ")));
  const speed = element("span", undefined, "leader-speed");
  const gap = leaderSpeed != null && Number(e.display_speed) < leaderSpeed ? "−" + (leaderSpeed - Number(e.display_speed)).toFixed(2) : null;
  speed.append(element("strong", Number(e.display_speed).toFixed(2)), element("small", gap || unit, gap ? "leader-gap" : ""));
  const evidence = element("span", e.capture_mode === "simulated" ? "Simulated" : e.clocking_method === "QR" ? "QR scan" : e.capture_mode === "automatic" ? "Auto reader" : e.capture_mode || "Unknown capture", "member-evidence " + (e.capture_mode === "simulated" ? "is-simulated" : ""));
  identity.append(evidence);
  const arrow = element("span", "Details", "leader-chevron");
  arrow.setAttribute("aria-hidden", "true");
  head.append(number, avatar(e), identity, speed, arrow);
  const details = element("div", undefined, "leader-details");
  details.hidden = true;
  const fields = [
    ["Owner", e.owner_name],
    ["Distance", Number(e.distance_meters).toFixed(0) + " m"],
    ["Capture", e.capture_mode === "simulated" ? "SIMULATED — TEST ONLY" : e.capture_mode],
    ["Qualification", e.qualifying_status || "Pending review"],
    ["Result", "Not official yet"]
  ];
  if (ranked) fields.unshift(["Leaderboard", e.leaderboard]);
  for (const [label, value] of fields) {
    const cell = element("div", undefined, "leader-detail");
    cell.append(element("small", label), element("strong", value == null ? "—" : value));
    details.append(cell);
  }
  head.addEventListener("click", () => {
    details.hidden = !details.hidden;
    head.setAttribute("aria-expanded", String(!details.hidden));
  });
  row.append(head, details);
  return row;
}
function drawStandings(data) {
  $("member-race-name").textContent = data.race_name || "Selected race";
  $("member-race-release").textContent = data.release_at
    ? "Released " + PHTime.dateTime(data.release_at)
    : "Not released yet";
  $("member-arrived").textContent = String(data.arrived_entries);
  $("member-transit").textContent = String(Math.max(0, data.registered_entries - data.arrived_entries));
  $("member-arrived-pct").textContent = data.registered_entries
    ? (100 * data.arrived_entries / data.registered_entries).toFixed(1) + "% of registered pigeons" : "Eligible arrivals";
  $("member-participants").textContent = data.active_participants == null ? "—" : String(data.active_participants);
  const speeds = data.entries.map(e => Number(e.display_speed)).filter(Number.isFinite);
  $("member-top-speed").textContent = speeds.length ? Math.max(...speeds).toLocaleString(undefined,{maximumFractionDigits:2}) : "—";
  $("member-speed-unit").textContent = (data.speed_unit || "m/min");
  const arrivals = [...data.entries].sort((a,b) => a.arrival_order - b.arrival_order);
  const unit = data.speed_unit || "m/min";
  const ranked = [...data.entries].filter(e => e.rank != null).sort((a,b) =>
    a.leaderboard.localeCompare(b.leaderboard) || a.rank - b.rank);
  $("arrival-order").replaceChildren(...(arrivals.length ? arrivals.map(e =>
    leaderboardRow(e, e.arrival_order, unit)) :
    [element("p", "No eligible arrivals yet.", "muted empty-board")]));
  drawRankings(data, ranked, unit);
  $("standings-status").textContent = data.possibly_truncated ?
    "Showing the first 1,000 arrivals" :
    data.arrived_entries + (data.arrived_entries === 1 ? " arrival so far" : " arrivals so far");
  $("leader-arrived").textContent = data.arrived_entries;
  $("leader-qualified").textContent = ranked.length;
  $("leader-fastest").textContent = arrivals.length ? Math.max(...arrivals.map(e => Number(e.display_speed))).toFixed(2) : "—";
  $("leader-unit").textContent = unit;
}

let board = "member";
let lastStandings = null;
function boardRows(ranked) {
  if (board === "lofts") {
    // Each loft's best ranked bird, re-ranked by speed.
    const best = new Map();
    for (const e of ranked) {
      const current = best.get(e.loft_id);
      if (!current || Number(e.display_speed) > Number(current.display_speed)) best.set(e.loft_id, e);
    }
    return [...best.values()].sort((a, b) => Number(b.display_speed) - Number(a.display_speed))
      .map((e, i) => ({ ...e, rank: i + 1 }));
  }
  return ranked.filter(e => board === "all" || e.leaderboard === board || (board === "member" && e.leaderboard === "combined"));
}
function drawRankings(data, ranked, unit) {
  lastStandings = { data, ranked, unit };
  const boards = new Set(ranked.map(e => e.leaderboard));
  const options = boards.has("combined") ? [["all", "All"], ["lofts", "Lofts"]] :
    [["member", "Members"], ...(boards.has("guest") ? [["guest", "Guests"]] : []), ["lofts", "Lofts"]];
  if (!options.some(([key]) => key === board)) board = options[0][0];
  $("board-tabs").replaceChildren(...options.map(([key, label]) => {
    const tab = element("button", `${label}${key === "lofts" ? "" : " · " + ranked.filter(e => key === "all" || e.leaderboard === key || (key === "member" && e.leaderboard === "combined")).length}`, "board-tab");
    tab.type = "button"; tab.setAttribute("role", "tab"); tab.setAttribute("aria-selected", String(key === board));
    tab.addEventListener("click", () => { board = key; drawRankings(data, ranked, unit); });
    return tab;
  }));
  const rows = boardRows(ranked);
  const podiumRows = rows.filter(e => e.rank <= 3).map(e => ({ ...e, simulated: e.capture_mode === "simulated" }));
  const podium = window.RaceMap ? window.RaceMap.buildPodium(podiumRows, { unit, photo: (id, holder) => {
    if (rows.find(r => r.loft_id === id)?.loft_has_photo) loftPhoto(id, holder);
  } }) : element("div");
  if (!podiumRows.length) podium.append(element("li", data.release_at ? "No ranked arrivals yet." : "The race has not been released.", "race-podium-empty"));
  $("member-podium").replaceChildren(podium);
  const leaderSpeed = rows.length ? Number(rows[0].display_speed) : null;
  $("speed-ranking").replaceChildren(...(rows.length ? rows.map(e => leaderboardRow(e, e.rank, unit, true, leaderSpeed)) :
    [element("p", "No qualifying speed rankings yet. Below-minimum arrivals remain visible in arrival order.", "muted empty-board")]));
  const mine = rows.filter(e => e.mine);
  const you = $("member-you");
  you.hidden = !mine.length;
  if (mine.length) {
    const best = mine[0];
    const gap = leaderSpeed != null && Number(best.display_speed) < leaderSpeed ? "−" + (leaderSpeed - Number(best.display_speed)).toFixed(2) : "Leading";
    const text = element("span", undefined, "member-you-text");
    text.append(element("strong", "You · best bird"), element("small", `${best.official_ring_number} · ${mine.length} of your birds ranked`));
    const speed = element("span", undefined, "member-you-speed");
    speed.append(element("strong", Number(best.display_speed).toFixed(2)), element("small", gap, gap === "Leading" ? "" : "leader-gap"));
    you.replaceChildren(element("span", String(best.rank), "member-you-rank"), avatar(best), text, speed);
  }
}

let activeTab = "feed";
function showTab(name) {
  activeTab = name;
  document.querySelectorAll(".member-tabs [role=tab]").forEach(tab => tab.setAttribute("aria-selected", String(tab.dataset.tab === name)));
  document.querySelectorAll(".member-tab").forEach(panel => { panel.hidden = panel.dataset.tab !== name; });
  if (name === "map") raceMapView?.resize();
}
document.querySelectorAll(".member-tabs [role=tab]").forEach(tab => {
  tab.addEventListener("click", () => showTab(tab.dataset.tab));
  tab.addEventListener("keydown", (event) => {
    if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
    const tabs = [...document.querySelectorAll(".member-tabs [role=tab]")];
    const next = tabs[(tabs.indexOf(tab) + (event.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
    next.focus(); showTab(next.dataset.tab);
  });
});

function draw(data) {
  $("welcome").textContent = "Welcome, " + data.full_name;
  const races = data.races ? data.races.map(r => ({ id: r.id, name: r.name, status: r.status })) :
    [...new Map(data.race_entries.map(e => [e.race_id, {id:e.race_id,name:e.race_name,status:e.race_status}])).values()];
  const select = $("standings-race");
  if (!races.some(r => r.id === selectedRace)) selectedRace = races.find(r => r.status === "active")?.id || races[0]?.id || "";
  select.replaceChildren(...(races.length ? races.map(r => {
    const option = element("option",r.name + " (" + r.status + ")");
    option.value = r.id; return option;
  }) : [element("option", "No races yet")]));
  select.disabled = !races.length;
  select.value = selectedRace;
  if (!races.length) select.selectedIndex = 0;
  $("pigeon-count").textContent = data.pigeons.length;
  $("active-count").textContent = data.race_entries.filter(e => e.race_status === "active").length;
  $("scan-count").textContent = data.race_entries.filter(e => e.first_unrejected_scan_at).length;
  const birds = data.pigeons.map(p => item(p.name || p.official_ring_number, [
    ["Ring", p.official_ring_number], ["Loft", p.loft_name],
    ["RFID", p.has_active_rfid ? "Registered" : "Not registered"], ["Status", p.status]
  ]));
  const entryCards = data.race_entries.map(e => item(e.race_name, [
    ["Ring", e.official_ring_number], ["Race", e.race_status],
    ["Clocking", e.first_unrejected_scan_at ? "Scan detected (provisional)" : "No scan recorded"],
    ["Detected at", PHTime.dateTimeSeconds(e.first_unrejected_scan_at)]
  ]));
  $("pigeons").replaceChildren(...(birds.length ? birds : [element("p","No pigeons registered yet.","muted")]));
  $("entries").replaceChildren(...(entryCards.length ? entryCards : [element("p","No race entries yet.","muted")]));
}
async function refresh() {
  if (!token) return;
  if (busy) { refreshPending = true; return; }
  busy = true;
  const current = generation;
  try {
    const data = await request("/member/overview");
    if (current !== generation) return;
    draw(data);
    const requestedRace = selectedRace;
    if (requestedRace) {
      try {
        const standings = await request("/member/races/" + encodeURIComponent(requestedRace) + "/standings");
        if (current !== generation || requestedRace !== selectedRace) return;
        drawStandings(standings);
        raceMap()?.update(requestedRace);
        feed()?.show(requestedRace);
        countdown()?.set(standings.schedule);
        const notice = window.RaceSchedule?.latestNotice(standings.schedule);
        $("member-schedule-notice").replaceChildren(...(notice ? [notice] : []));
      } catch (err) {
        if (current === generation && requestedRace === selectedRace) $("standings-status").textContent = "Standings unavailable: " + err.message;
      }
    } else {
      raceMapView?.clear(); memberCountdown?.clear(); raceFeed?.clear();
      $("member-schedule-notice").replaceChildren();
      $("member-race-name").textContent = "No race selected";
      $("member-race-release").textContent = "No races in your club yet. Ask your club to publish one.";
      for (const id of ["member-arrived","member-transit","member-top-speed","member-participants"]) $(id).textContent = "—";
      $("member-arrived-pct").textContent = "Eligible arrivals";
      $("member-speed-unit").textContent = "Observed · provisional";
      $("arrival-order").replaceChildren();
      $("speed-ranking").replaceChildren();
      $("standings-status").textContent = "No race entries yet.";
    }
    director()?.refresh();
    registration()?.refresh();
    if (!quickScanPanel?.ready) { void quickScan()?.refresh(); if (quickScanPanel) quickScanPanel.ready = true; }
    $("sync-status").textContent = "Updated " + PHTime.clock();
  } catch (err) {
    if (current === generation) $("sync-status").textContent = "Update failed: " + err.message;
  } finally {
    busy = false;
    if (token && refreshPending) { refreshPending = false; queueMicrotask(refresh); }
    else if (current === generation && token) {
      if (refreshPending) { refreshPending = false; queueMicrotask(refresh); }
      else timer = setTimeout(refresh, 15000);
    }
  }
}
$("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  $("login-error").textContent = "";
  const submit = event.currentTarget.querySelector("button");
  submit.disabled = true;
  try {
    const form = new FormData(event.currentTarget);
    const auth = await request("/auth/login", {method:"POST", body:JSON.stringify({
      email:form.get("email"),password:form.get("password")})});
    token = auth.access_token;
    const me = await request("/auth/me");
    if (me.role !== "member") { clearSession("This dashboard is for member accounts only."); return; }
    generation += 1;
    scheduleRenewal(auth.expires_in);
    $("login-panel").hidden = true; $("workspace").hidden = false; $("signout").hidden = false;
    refresh();
    messages()?.refresh();
  } catch (err) { clearSession(err.message); }
  finally { submit.disabled = false; }
});
$("signout").addEventListener("click", () => clearSession());
$("refresh").addEventListener("click", () => {clearTimeout(timer);refresh();});
document.addEventListener("visibilitychange", () => {if (!document.hidden && token) {clearTimeout(timer);refresh();}});

$("standings-race").addEventListener("change", (event) => {
  selectedRace = event.target.value;
  $("arrival-order").replaceChildren();
  $("speed-ranking").replaceChildren();
  $("standings-status").textContent = "Loading selected race standings…";
  clearTimeout(timer);
  refresh();
});

// A recorded arrival shows up in the rankings without waiting for the next poll.
$("quick-scan").addEventListener("arrival", () => { if (token && !busy) { clearTimeout(timer); refresh(); } else refreshPending = true; });
