"use strict";
/*
  Self-service registration for members and guests, shared by the member page and
  the QR clocking page:
  - scan a club ring's label (camera, USB scanner or paste) to request a pigeon
    registration on your loft;
  - request entry of your pigeons into races open for registration;
  - follow your requests and the club's decisions.
  `call(method, path, body)` is supplied by the host page and adds the session.
*/
(function () {
  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }
  function labelled(text, input) { const label = el("label", "", text); label.append(input); return label; }
  const when = (value) => value ? new Date(value).toLocaleString("en-PH", { timeZone: "Asia/Manila", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false }) + " PHT" : "";

  /* Ring labels carry {version:1,type:"ring",ring,code}. */
  function parseRingLabel(raw) {
    const text = String(raw || "").replace(/[\r\n]+$/, "");
    let data;
    try { data = JSON.parse(text); } catch { throw new Error("Scan the QR label on the club ring."); }
    if (data?.version !== 1 || data.type !== "ring" || typeof data.code !== "string" || !/^[A-Za-z0-9_-]{16,128}$/.test(data.code)) {
      throw new Error("This is not a club ring label.");
    }
    return { ring: String(data.ring || ""), code: data.code };
  }

  class Registration {
    constructor(root, call) {
      this.root = root;
      this.call = call;
      this.stream = null;
      this.run = 0;
      this.build();
    }

    build() {
      this.root.classList.add("registration-panel");
      this.root.replaceChildren();
      const heading = el("div", "section-title");
      heading.append(el("h2", "", "Register pigeons and races"));
      this.status = el("p", "field-help registration-status");
      this.status.setAttribute("role", "status");

      // 1. Register a pigeon by scanning its ring label.
      const ringBox = el("details", "registration-block");
      ringBox.append(el("summary", "", "Register a pigeon by scanning its ring label"));
      ringBox.append(el("p", "field-help", "Use the QR label your club gave you with the ring. Your club approves the registration."));
      this.cameraButton = el("button", "outline", "Scan ring label with camera"); this.cameraButton.type = "button";
      this.stopButton = el("button", "outline", "Stop camera"); this.stopButton.type = "button"; this.stopButton.hidden = true;
      this.video = el("video", "registration-video"); this.video.playsInline = true; this.video.muted = true; this.video.hidden = true;
      this.canvas = el("canvas"); this.canvas.hidden = true;
      const ringForm = el("form", "registration-form");
      this.labelInput = el("input"); this.labelInput.type = "password"; this.labelInput.autocomplete = "off"; this.labelInput.maxLength = 512;
      this.labelInput.placeholder = "Scanned label appears here";
      this.nameInput = el("input"); this.nameInput.maxLength = 200;
      const ringSubmit = el("button", "primary", "Request registration"); ringSubmit.type = "submit";
      ringForm.append(labelled("Ring label (USB scanner or paste)", this.labelInput), labelled("Pigeon name (optional)", this.nameInput), ringSubmit);
      ringBox.append(this.cameraButton, this.stopButton, this.video, this.canvas, ringForm);
      this.cameraButton.addEventListener("click", () => this.startCamera());
      this.stopButton.addEventListener("click", () => this.stopCamera());
      ringForm.addEventListener("submit", (event) => { event.preventDefault(); this.registerRing(this.labelInput.value, ringSubmit); });

      // 2. Request a race entry.
      const entryBox = el("details", "registration-block");
      entryBox.append(el("summary", "", "Enter a pigeon in a race"));
      const entryForm = el("form", "registration-form");
      this.raceSelect = el("select"); this.raceSelect.required = true;
      this.pigeonSelect = el("select"); this.pigeonSelect.required = true;
      this.methodSelect = el("select");
      this.methodSelect.add(new Option("QR scan", "QR")); this.methodSelect.add(new Option("RFID ring", "RFID"));
      const entrySubmit = el("button", "primary", "Request entry"); entrySubmit.type = "submit";
      entryForm.append(labelled("Race open for registration", this.raceSelect), labelled("Your pigeon", this.pigeonSelect),
        labelled("Clocking method", this.methodSelect), el("p", "field-help", "RFID needs a chip linked to the pigeon's ring. Your club approves each entry."), entrySubmit);
      entryBox.append(entryForm);
      entryForm.addEventListener("submit", (event) => { event.preventDefault(); this.requestEntry(entrySubmit); });
      this.pigeonSelect.addEventListener("change", () => this.syncMethod());

      // 3. Requests.
      const requests = el("details", "registration-block");
      requests.open = true;
      requests.append(el("summary", "", "My requests"));
      this.requestList = el("ul", "registration-requests");
      requests.append(this.requestList);

      this.root.append(heading, this.status, ringBox, entryBox, requests);
    }

    say(text, error = false) { this.status.textContent = text; this.status.classList.toggle("error", error); }

    async refresh() {
      try {
        const [races, pigeons, mine] = await Promise.all([
          this.call("GET", "/member/open-races"), this.call("GET", "/member/pigeons"), this.call("GET", "/member/registrations")]);
        this.pigeons = pigeons;
        const keep = (select) => select.value;
        const race = keep(this.raceSelect), pigeon = keep(this.pigeonSelect);
        this.raceSelect.replaceChildren(new Option(races.length ? "Select a race" : "No races open for registration", ""));
        for (const r of races) this.raceSelect.add(new Option(`${r.name}${r.scheduled_release_at ? " · release " + when(r.scheduled_release_at) : ""}`, r.id));
        this.pigeonSelect.replaceChildren(new Option(pigeons.length ? "Select a pigeon" : "No registered pigeons yet", ""));
        for (const p of pigeons.filter(p => p.status === "active")) this.pigeonSelect.add(new Option(p.official_ring_number + (p.name ? " · " + p.name : ""), p.id));
        if ([...this.raceSelect.options].some(o => o.value === race)) this.raceSelect.value = race;
        if ([...this.pigeonSelect.options].some(o => o.value === pigeon)) this.pigeonSelect.value = pigeon;
        this.syncMethod();
        this.renderRequests(mine);
      } catch (error) { if (error.name !== "AbortError") this.say(error.message, true); }
    }

    syncMethod() {
      const pigeon = (this.pigeons || []).find(p => p.id === this.pigeonSelect.value);
      const rfid = this.methodSelect.querySelector('option[value="RFID"]');
      rfid.disabled = !pigeon?.has_active_rfid;
      if (rfid.disabled && this.methodSelect.value === "RFID") this.methodSelect.value = "QR";
    }

    renderRequests(mine) {
      this.requestList.replaceChildren();
      const label = { pending: "Waiting for approval", approved: "Approved", rejected: "Rejected", cancelled: "Cancelled" };
      for (const r of mine.pigeon_registrations) {
        const item = el("li", "request-" + r.status);
        item.append(el("strong", "", `Pigeon ${r.ring_number}${r.pigeon_name ? " · " + r.pigeon_name : ""}`),
          el("span", "", `${label[r.status]} · ${when(r.decided_at || r.requested_at)}`));
        if (r.decision_reason) item.append(el("span", "", "Reason: " + r.decision_reason));
        this.requestList.append(item);
      }
      for (const r of mine.entry_requests) {
        const item = el("li", "request-" + r.status);
        item.append(el("strong", "", `${r.race_name} · ${r.official_ring_number} · ${r.expected_method === "QR" ? "QR scan" : "RFID"}`),
          el("span", "", `${label[r.status]} · ${when(r.decided_at || r.requested_at)}`));
        if (r.decision_reason) item.append(el("span", "", "Reason: " + r.decision_reason));
        if (r.status === "pending") {
          const cancel = el("button", "outline small", "Cancel request"); cancel.type = "button";
          cancel.addEventListener("click", async () => {
            cancel.disabled = true;
            try { await this.call("POST", `/member/entry-requests/${encodeURIComponent(r.id)}/cancel`, {}); await this.refresh(); }
            catch (error) { this.say(error.message, true); cancel.disabled = false; }
          });
          item.append(cancel);
        }
        this.requestList.append(item);
      }
      if (!this.requestList.children.length) this.requestList.append(el("li", "muted", "No requests yet."));
    }

    async registerRing(raw, button) {
      let label;
      try { label = parseRingLabel(raw); } catch (error) { this.say(error.message, true); return; }
      button.disabled = true;
      try {
        const result = await this.call("POST", "/member/rings/register", { code: label.code, pigeon_name: this.nameInput.value.trim() || null });
        this.labelInput.value = ""; this.nameInput.value = "";
        this.say(`Ring ${result.ring_number} sent for approval.${result.loft_verified ? "" : " Your loft location still needs club verification."}`);
        await this.refresh();
      } catch (error) { this.say(error.message, true); }
      finally { button.disabled = false; }
    }

    async requestEntry(button) {
      button.disabled = true;
      try {
        await this.call("POST", "/member/entry-requests", { race_id: this.raceSelect.value, pigeon_id: this.pigeonSelect.value,
          expected_method: this.methodSelect.value });
        this.say("Entry request sent. Your club will approve it.");
        await this.refresh();
      } catch (error) { this.say(error.message, true); }
      finally { button.disabled = false; }
    }

    stopCamera() {
      this.run++;
      if (this.stream) this.stream.getTracks().forEach(t => t.stop());
      this.stream = null;
      this.video.srcObject = null; this.video.hidden = true;
      this.stopButton.hidden = true; this.cameraButton.disabled = false;
    }

    async startCamera() {
      if (!window.jsQR || !navigator.mediaDevices?.getUserMedia || !window.isSecureContext) { this.say("Camera scanning needs HTTPS and camera access. Use a USB scanner or paste the label.", true); return; }
      this.stopCamera();
      const run = this.run;
      this.cameraButton.disabled = true;
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: { ideal: "environment" } } });
        if (run !== this.run) { stream.getTracks().forEach(t => t.stop()); return; }
        this.stream = stream;
        this.video.srcObject = stream; this.video.hidden = false; this.stopButton.hidden = false;
        await this.video.play();
        this.say("Point the camera at the ring's QR label.");
        const context = this.canvas.getContext("2d", { willReadFrequently: true });
        const capture = () => {
          if (run !== this.run) return;
          if (this.video.readyState >= 2 && this.video.videoWidth) {
            this.canvas.width = Math.min(this.video.videoWidth, 960);
            this.canvas.height = Math.round(this.video.videoHeight * this.canvas.width / this.video.videoWidth);
            context.drawImage(this.video, 0, 0, this.canvas.width, this.canvas.height);
            const frame = context.getImageData(0, 0, this.canvas.width, this.canvas.height);
            const code = window.jsQR(frame.data, frame.width, frame.height);
            if (code) {
              this.stopCamera();
              try { const label = parseRingLabel(code.data); this.labelInput.value = code.data; this.say(`Ring ${label.ring} scanned. Add a name if you like, then request registration.`); }
              catch (error) { this.say(error.message, true); }
              return;
            }
          }
          setTimeout(capture, 200);
        };
        capture();
      } catch { if (run === this.run) { this.stopCamera(); this.say("Camera unavailable or permission denied. Use a USB scanner or paste the label.", true); } }
    }

    clear() { this.stopCamera(); this.requestList.replaceChildren(); this.say(""); }
  }

  window.Registration = { create: (root, call) => new Registration(root, call), parseRingLabel };
})();
