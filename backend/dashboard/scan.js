"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const QR_ROLES = ["guest", "member"];
  let token = null, owner = null, renewTimer = null, generation = 0, stream = null, cameraRun = 0, controller = new AbortController();
  let session = new QRClocking.ScanSession(() => crypto.randomUUID());
  // Scans made before sign-in. Kept in memory only; the QR token is dropped once the server has it.
  const claims = [];
  let claimTicker = null, registrationPanel = null, raceFeed = null, messagesPanel = null, entryRaces = new Map();
  const feedCall = (method, path, body) => request(path, method === "GET" ? undefined : (body || {}));
  const feedRaw = async (path, options = {}) => { const r = await fetch(path, { ...options, cache: "no-store", credentials: "omit", headers: { ...(options.headers || {}), Authorization: `Bearer ${token}` } }); if (!r.ok) { let d = (window.HumanError ? HumanError.forStatus(r.status) : "Request failed (" + r.status + ")"); try { const b = await r.clone().json(); if (typeof b.detail === "string") d = b.detail; } catch {} throw new Error(d); } return r; };
  const feed = () => raceFeed || (window.FeedMessages ? (raceFeed = new window.FeedMessages.RaceFeed($("race-feed"), feedCall, feedRaw)) : null);
  const messages = () => messagesPanel || (window.FeedMessages ? (messagesPanel = new window.FeedMessages.Chat(feedCall)) : null);
  const registration = () => registrationPanel || (window.Registration ? (registrationPanel = window.Registration.create($("registration"),
    (method, path, body) => request(path, method === "GET" ? undefined : (body || {})))) : null);
  function status(text, error = false) { $("scan-status").textContent = text; $("scan-status").classList.toggle("error", error); }
  function stopCamera() {
    cameraRun++;
    if (stream) stream.getTracks().forEach((track) => track.stop());
    stream = null;
    $("scan-video").srcObject = null;
    $("scan-video").hidden = true;
    for (const id of ["scan-camera-stop", "scan-first-stop"]) $(id).hidden = true;
    for (const id of ["scan-camera-start", "scan-first-camera"]) $(id).disabled = false;
  }
  function signOut(text = "Signed out.") {
    generation++;
    controller.abort(); controller = new AbortController();
    stopCamera(); clearTimeout(renewTimer); token = null; owner = null; session.clear();
    $("scan-outbox").replaceChildren();
    session = new QRClocking.ScanSession(() => crypto.randomUUID());
    $("scan-workspace").hidden = true; $("scan-login").hidden = false;
    $("scan-pending").hidden = true; $("scan-pending-list").replaceChildren(); registrationPanel?.clear(); raceFeed?.clear(); messagesPanel?.clear(); entryRaces = new Map();
    $("scan-account").textContent = "";
    $("scan-entry").replaceChildren(new Option("Select an entry", ""));
    $("scan-login-form").reset(); $("scan-form").reset();
    for (const id of ['scan-submit','scan-token','scan-entry','scan-source','scan-reload','scan-camera-start','scan-recover']) $(id).disabled=false;
    setScanFirstMode();
    status(text);
  }
  async function request(path, body) {
    const version = generation;
    const response = await fetch(path, { method: body ? "POST" : "GET", credentials: "omit", cache: "no-store",
      redirect: "error", signal: controller.signal,
      headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      ...(body ? { body: JSON.stringify(body) } : {}) });
    let data; try { data = await response.json(); } catch { throw new Error("Unconfirmed response. Retry the same scan."); }
    if (version !== generation) throw new DOMException("Session changed", "AbortError");
    if (response.status === 401 && token && data.detail !== 'Invalid or expired clocking token') { signOut("Session is no longer valid. Sign in to recover receipts."); throw new DOMException("Signed out", "AbortError"); }
    if (!response.ok) {
      const error = new Error(response.status === 429 ? `Too many requests. Retry in ${response.headers.get('Retry-After') || '60'} seconds using the same code.` :
        (typeof data.detail === "string" ? data.detail : "Submission rejected. Check your entry and clocking code."));
      error.status = response.status; throw error;
    }
    return data;
  }
  // Guests may wait hours for an arrival; renew the token five minutes before expiry.
  function scheduleRenewal(expiresInSeconds) {
    clearTimeout(renewTimer);
    renewTimer = setTimeout(async () => {
      const current = token;
      try {
        const data = await request("/auth/refresh", {});
        if (token === current) { token = data.access_token; scheduleRenewal(data.expires_in); }
      } catch (error) {
        if (token === current && error.name !== "AbortError") scheduleRenewal(330);
      }
    }, Math.max(30, expiresInSeconds - 300) * 1000);
  }
  async function loadEntries() {
    const entries = await request("/clocking/qr/entries");
    $("scan-entry").replaceChildren(new Option("Select an entry", ""));
    entryRaces = new Map(entries.map((entry) => [entry.entry_id, entry.race_id]));
    for (const entry of entries) $("scan-entry").add(new Option(`${entry.race_name} · ${entry.official_ring_number}`, entry.entry_id));
    if (entries.length === 1) $("scan-entry").selectedIndex = 1;
    feed()?.show(entryRaces.get($("scan-entry").value) || entries[0]?.race_id || "");
    status(entries.length ? "Select your entry, then scan." : "No active QR entries. Ask your club to check your registration and race release.");
  }
  async function submit(raw, source) {
    if (!token || session.busy) return;
    const version = generation;
    const controls = ["scan-submit", "scan-token", "scan-entry", "scan-source", "scan-reload", "scan-camera-start"];
    controls.forEach((id) => { $(id).disabled = true; });
    try {
      const account = owner;
      const result = await session.submit(raw, $("scan-entry").value, source, async (body) => {
        if (version !== generation || account !== owner || !token) throw new DOMException('Session changed','AbortError');
        await QROutbox.update(account, body.idempotency_key, 'sending');
        try {
          const reply = await request('/clocking/qr/scans', body);
          if (!QRClocking.isConfirmed(reply)) throw new Error('Unconfirmed response. Retry the same scan.');
          await QROutbox.update(account, body.idempotency_key, reply.status === 'invalid' ? 'rejected' : 'received', reply);
          return reply;
        } catch (error) {
          await QROutbox.update(account, body.idempotency_key, [401,403,409,422].includes(error.status) ? 'needs review' : 'queued');
          throw error;
        }
      });
      if (version !== generation) return;
      $("scan-token").value = "";
      status(`Scan received. Status: ${result.status}. Reference: ${result.event_id}. This is not an official result.`);
    } catch (error) {
      if (version === generation && error.name !== "AbortError") status(error instanceof TypeError ? "Connection failed. Retry the same scan." : error.message, true);
    } finally {
      if (version === generation) controls.forEach((id) => { $(id).disabled = false; });
      if (version === generation && token) $("scan-token").focus();
      if (version === generation && owner) await renderOutbox().catch(() => status('Recovery storage is unavailable. Keep the page open and contact your club.', true));
    }
  }

  /* ---------- Scan first, sign in after ---------- */
  const clockTime = (iso) => new Date(iso).toLocaleTimeString("en-PH", { timeZone: "Asia/Manila", hour12: false }) + " PHT";
  function remaining(item) {
    const ms = new Date(item.confirm_by).getTime() - (Date.now() + item.offset);
    const total = Math.max(0, Math.floor(ms / 1000));
    return { ms, text: `${String(Math.floor(total / 60)).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}` };
  }
  function setScanFirstMode() {
    $("scan-first-heading").textContent = token ? "Scan arrival" : "Pigeon arrived? Scan first";
  }
  function renderClaims() {
    const list = $("scan-claims");
    list.replaceChildren();
    let ticking = false;
    for (const item of claims) {
      const row = document.createElement("li");
      let state = item.state;
      if (state === "pending" && remaining(item).ms <= 0) state = item.state = "expired";
      row.dataset.state = state;
      const head = document.createElement("strong");
      const detail = document.createElement("span");
      if (state === "sending") { head.textContent = "Sending scan…"; detail.textContent = "Keep this page open."; }
      else if (state === "retrying") { head.textContent = "No connection. Retrying…"; detail.textContent = "The time is recorded when the scan reaches the server."; }
      else if (state === "pending") {
        ticking = true;
        head.textContent = `Arrival recorded at ${clockTime(item.received_at)}`;
        detail.className = "scan-claim-clock";
        detail.textContent = token ? "Confirming…" : `Sign in to confirm within ${remaining(item).text}`;
      } else if (state === "confirmed") { head.textContent = `Confirmed · arrival ${clockTime(item.received_at)}`; detail.textContent = "Recorded with the time of the scan. The club reviews it before it counts."; }
      else if (state === "expired") { head.textContent = `Not confirmed in time · scan at ${clockTime(item.received_at)}`; detail.textContent = "This scan does not count. Scan again if your pigeon is still at the loft and the race is open."; }
      else { head.textContent = "Scan not recorded"; detail.textContent = item.message || "Try again."; }
      row.append(head, detail);
      list.append(row);
    }
    clearInterval(claimTicker);
    claimTicker = ticking ? setInterval(renderClaims, 1000) : null;
  }
  async function sendClaim(item) {
    item.state = "sending"; renderClaims();
    try {
      const reply = await request("/clocking/qr/claims", { entry_id: item.entry_id, token: item.qrToken,
        scan_id: item.scan_id, capture_source: item.source });
      Object.assign(item, { claim_id: reply.claim_id, received_at: reply.received_at, confirm_by: reply.confirm_by,
        offset: new Date(reply.server_time).getTime() - Date.now(), state: reply.status === "confirmed" ? "confirmed" : "pending" });
      delete item.qrToken;
      if (item.state === "pending" && token) await confirmClaim(item);
      else status(token ? "Arrival recorded." : `Arrival recorded at ${clockTime(item.received_at)}. Now sign in below to confirm it within ${remaining(item).text}.`);
    } catch (error) {
      if (error.name === "AbortError") { item.state = "retrying"; setTimeout(() => sendClaim(item), 1000); }
      else if (error instanceof TypeError) { item.state = "retrying"; setTimeout(() => sendClaim(item), 5000); }
      else { item.state = "failed"; item.message = error.message; delete item.qrToken; status(error.message, true); }
    }
    renderClaims();
  }
  async function confirmClaim(item) {
    try {
      const reply = await request(`/clocking/qr/claims/${encodeURIComponent(item.claim_id)}/confirm`, {});
      item.state = "confirmed"; item.event_id = reply.event_id;
      status(`Arrival confirmed with the scan time ${clockTime(item.received_at)}. This is not an official result.`);
    } catch (error) {
      if (error.name === "AbortError") return;
      if (error.status === 409) item.state = "expired";
      else if (error.status === 403) { item.state = "failed"; item.message = "This code belongs to another account's entry. Sign in with that account to confirm it."; }
      else { item.message = error.message; }
      status(item.message || error.message, true);
    }
    renderClaims();
  }
  async function scanFirst(raw, source) {
    let parsed;
    try { parsed = QRClocking.parsePayload(raw); } catch (error) { status(error.message, true); return; }
    if (claims.filter(c => ["sending", "retrying"].includes(c.state)).length) { status("A scan is still being sent. Keep this page open.", true); return; }
    const item = { scan_id: crypto.randomUUID(), entry_id: parsed.entry_id, qrToken: parsed.token, source, state: "sending", offset: 0 };
    claims.unshift(item);
    if (claims.length > 20) claims.length = 20;
    await sendClaim(item);
  }
  async function afterSignIn() {
    for (const item of claims) if (item.state === "pending") await confirmClaim(item);
    try {
      const mine = new Set(claims.map(c => c.claim_id));
      const pending = (await request("/clocking/qr/claims/pending")).filter(p => !mine.has(p.claim_id));
      $("scan-pending-list").replaceChildren();
      for (const claim of pending) {
        const row = document.createElement("li");
        const text = document.createElement("span");
        text.textContent = `${claim.race_name} · ${claim.official_ring_number} · scanned ${clockTime(claim.received_at)}`;
        const button = document.createElement("button");
        button.type = "button"; button.className = "outline small"; button.textContent = "Confirm this scan";
        button.addEventListener("click", async () => {
          button.disabled = true;
          try { await request(`/clocking/qr/claims/${encodeURIComponent(claim.claim_id)}/confirm`, {}); text.textContent += " · confirmed"; button.remove(); }
          catch (error) { if (error.name !== "AbortError") { text.textContent += " · " + error.message; button.disabled = false; } }
        });
        row.append(text, button);
        $("scan-pending-list").append(row);
      }
      $("scan-pending").hidden = pending.length === 0;
    } catch {
      // The pending list is a convenience; never let it replace a more important status message.
      $("scan-pending").hidden = true;
    }
  }

  /* ---------- Camera ---------- */
  async function runCamera(startButton, stopButton, guard, onCode) {
    if (!navigator.mediaDevices?.getUserMedia || !window.isSecureContext) { status("Camera scanning needs HTTPS and camera access. You can use a USB scanner or paste the code.", true); return; }
    stopCamera(); const run = cameraRun;
    startButton.disabled = true;
    try {
      const acquired = await navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 } } });
      if (run !== cameraRun || !guard() || document.hidden) { acquired.getTracks().forEach((track) => track.stop()); return; }
      stream = acquired;
      const video = $("scan-video"); video.srcObject = stream; video.hidden = false;
      stopButton.hidden = false;
      await video.play();
      status("Point the camera at your clocking QR code.");
      const canvas = $("scan-canvas"), context = canvas.getContext("2d", { willReadFrequently: true });
      async function capture() {
        if (run !== cameraRun) return;
        try {
          if (video.readyState >= 2 && video.videoWidth) {
            canvas.width = Math.min(video.videoWidth, 960);
            canvas.height = Math.round(video.videoHeight * canvas.width / video.videoWidth);
            context.drawImage(video, 0, 0, canvas.width, canvas.height);
            const frame = context.getImageData(0, 0, canvas.width, canvas.height);
            const code = jsQR(frame.data, frame.width, frame.height);
            if (code) { stopCamera(); await onCode(code.data); return; }
          }
          setTimeout(capture, 200);
        } catch { stopCamera(); status("Camera could not read the code. Try again or use a USB scanner.", true); }
      }
      void capture();
    } catch { if (run === cameraRun) { stopCamera(); status("Camera unavailable or permission denied. Use a USB scanner or paste the code.", true); } }
  }

  $("scan-login-form").addEventListener("submit", async (event) => {
    event.preventDefault(); const version = generation;
    const button = event.currentTarget.querySelector("button"); button.disabled = true;
    try {
      const form = new FormData(event.currentTarget);
      const data = await request("/auth/login", { email: form.get("email"), password: form.get("password") });
      token = data.access_token;
      $("scan-login-form").reset();
      const account = await request("/auth/me");
      if (!QR_ROLES.includes(account.role)) { signOut("Use your guest or member account for QR clocking."); return; }
      owner = account.id;
      scheduleRenewal(data.expires_in);
      if (!owner) throw new Error('Account identity unavailable. Sign in again.');
      session = new QRClocking.ScanSession(() => crypto.randomUUID(), (parsed, source) => QROutbox.prepare(owner, parsed, source));
      $("scan-account").textContent = account.full_name;
      $("scan-login").hidden = true; $("scan-workspace").hidden = false;
      setScanFirstMode();
      await loadEntries(); await renderOutbox().catch(() => status('Recovery storage is unavailable. Scans cannot be sent until storage is available.',true)); $("scan-token").focus();
      // The arrival time is the scan's receipt time, so confirming last costs nothing.
      await afterSignIn();
      void registration()?.refresh();
      void messages()?.refresh();
    } catch (error) { if (version === generation && error.name !== "AbortError") signOut(error.message); }
    finally { button.disabled = false; }
  });
  $("scan-form").addEventListener("submit", (event) => { event.preventDefault(); stopCamera(); void submit($("scan-token").value, $("scan-source").value); });
  $("scan-first-form").addEventListener("submit", (event) => {
    event.preventDefault(); stopCamera();
    const raw = $("scan-first-token").value; $("scan-first-token").value = "";
    void scanFirst(raw, "usb_qr");
  });
  $("scan-first-camera").addEventListener("click", () => runCamera($("scan-first-camera"), $("scan-first-stop"), () => true, (data) => scanFirst(data, "web_camera")));
  $("scan-first-stop").addEventListener("click", stopCamera);
  $("scan-signout").addEventListener("click", () => signOut());
  $("scan-reload").addEventListener("click", () => { stopCamera(); loadEntries().catch((error) => { if (error.name !== "AbortError") status(error.message, true); }); });
  $("scan-entry").addEventListener("change", () => { stopCamera(); $("scan-token").value = ""; if (entryRaces.get($("scan-entry").value)) feed()?.show(entryRaces.get($("scan-entry").value)); });
  $("scan-camera-stop").addEventListener("click", stopCamera);
  $("scan-camera-start").addEventListener("click", () => {
    if (!token || !$("scan-entry").value) { status("Select your race entry first.", true); return; }
    void runCamera($("scan-camera-start"), $("scan-camera-stop"), () => Boolean(token), (data) => submit(data, "web_camera"));
  });
  document.addEventListener("visibilitychange", () => { if (document.hidden) stopCamera(); });
  window.addEventListener("pagehide", () => signOut("Session closed."));
  async function renderOutbox() {
    const account = owner, version = generation;
    const items = await QROutbox.records(account);
    if (account !== owner || version !== generation) return;
    $("scan-outbox").replaceChildren();
    for (const item of items) {
      const row = document.createElement('li');
      row.textContent = `${item.state} · ${item.capture_source} · ${item.idempotency_key}${item.review ? ` · ${item.review}` : ''}`;
      $("scan-outbox").append(row);
    }
  }
  $("scan-recover").addEventListener('click', async () => {
    const account = owner, version = generation;
    if (!account) return;
    $("scan-recover").disabled = true;
    try {
      for (const item of await QROutbox.records(account)) {
        if (version !== generation) return;
        try {
          const receipt = await request(`/clocking/qr/receipts/${item.idempotency_key}`);
          session.reconcile(item.idempotency_key, receipt);
          await QROutbox.update(account, item.idempotency_key,
            receipt.status === 'invalid' || receipt.review_decision === 'reject' ? 'rejected' :
            receipt.blocking_flags.length ? 'needs review' : 'received', receipt);
        } catch (error) {
          if (error.status === 404) await QROutbox.update(account, item.idempotency_key, ['received','rejected','needs review'].includes(item.state) ? 'needs review' : 'queued');
          else throw error;
        }
      }
      if (version !== generation) return;
      await renderOutbox();
      status('Receipts checked. Queued records need the original code rescanned; expired codes or closed races need club review.');
    } catch (error) { if (version === generation && error.name !== 'AbortError') status(error.message, true); }
    finally { $("scan-recover").disabled = false; }
  });
})();
