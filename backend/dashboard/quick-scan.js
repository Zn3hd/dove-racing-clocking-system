/* Scan an arrival from a page where the member is already signed in.
   The time is the moment the claim reaches the server; the signed-in session confirms it at once.
   No storage, no logging; all text is set with textContent. */
(function () {
  "use strict";
  const clockTime = (iso) => new Date(iso).toLocaleTimeString("en-PH", { timeZone: "Asia/Manila", hour12: false }) + " PHT";
  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function cameraIcon() {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg"); svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true");
    for (const [tag, attrs] of [["path", { d: "M3 8a2 2 0 0 1 2-2h2.2l1.5-2h6.6l1.5 2H19a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" }],
                                ["circle", { cx: "12", cy: "13", r: "3.6" }]]) {
      const node = document.createElementNS(ns, tag);
      for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
      svg.append(node);
    }
    return svg;
  }

  class QuickScan {
    /* call(method, path, body) is the host page's signed-in JSON adapter.
       fabHost holds the round camera button (hidden with it on sign-out); root is the sheet. */
    constructor(root, call, fabHost = document.body) {
      this.root = root; this.call = call; this.stream = null; this.run = 0; this.busy = false;
      root.classList.add("quick-scan"); root.hidden = true;
      this.fab = el("button", "scan-fab"); this.fab.type = "button";
      this.fab.setAttribute("aria-label", "Scan arrival"); this.fab.title = "Scan arrival";
      this.fab.append(cameraIcon());
      this.badge = el("span", "scan-fab-badge"); this.badge.hidden = true; this.fab.append(this.badge);
      fabHost.append(this.fab);
      this.backdrop = el("div", "scan-backdrop"); this.backdrop.hidden = true;
      root.before(this.backdrop);
      const head = el("div", "quick-scan-head");
      const text = el("div", "quick-scan-text");
      text.append(el("strong", "", "Scan an arrival"), el("small", "", "Point the camera at the bird's clocking QR. You are signed in, so it is confirmed straight away."));
      this.closeButton = el("button", "quick-scan-close", "×"); this.closeButton.type = "button";
      this.closeButton.setAttribute("aria-label", "Close");
      head.append(text, this.closeButton);
      this.startButton = el("button", "quick-scan-start", "Start camera"); this.startButton.type = "button";
      this.video = el("video", "quick-scan-video"); this.video.hidden = true;
      this.video.muted = true; this.video.setAttribute("playsinline", ""); this.video.setAttribute("aria-label", "QR camera preview");
      this.canvas = el("canvas"); this.canvas.hidden = true;
      this.stopButton = el("button", "quick-scan-stop", "Stop camera"); this.stopButton.type = "button"; this.stopButton.hidden = true;
      const manual = el("details", "quick-scan-manual");
      manual.append(el("summary", "", "Use a USB scanner or paste the code"));
      this.form = el("form", "quick-scan-form");
      const label = el("label", "", "Clocking QR text");
      this.input = el("input"); this.input.autocomplete = "off"; this.input.spellcheck = false; this.input.maxLength = 1024;
      label.append(this.input);
      const send = el("button", "", "Record arrival"); send.type = "submit";
      this.form.append(label, send); manual.append(this.form);
      this.status = el("p", "quick-scan-status"); this.status.setAttribute("role", "status");
      this.pending = el("ul", "quick-scan-pending");
      root.replaceChildren(head, this.video, this.canvas, this.startButton, this.stopButton, manual, this.status, this.pending);
      this.fab.addEventListener("click", () => this.open());
      this.closeButton.addEventListener("click", () => this.close());
      this.backdrop.addEventListener("click", () => this.close());
      root.addEventListener("keydown", (event) => { if (event.key === "Escape") this.close(); });

      this.startButton.addEventListener("click", () => this.startCamera());
      this.stopButton.addEventListener("click", () => this.stopCamera());
      this.form.addEventListener("submit", (event) => {
        event.preventDefault(); this.stopCamera();
        const raw = this.input.value; this.input.value = "";
        void this.record(raw, "usb_qr");
      });
      document.addEventListener("visibilitychange", () => { if (document.hidden) this.stopCamera(); });
    }

    open() {
      this.root.hidden = false; this.backdrop.hidden = false; document.body.classList.add("scan-open");
      this.closeButton.focus();
      void this.refresh();
      void this.startCamera();
    }

    close() {
      this.stopCamera();
      this.root.hidden = true; this.backdrop.hidden = true; document.body.classList.remove("scan-open");
      this.fab.focus();
    }

    say(text, error = false) { this.status.textContent = text; this.status.classList.toggle("error", error); }

    stopCamera() {
      this.run += 1;
      if (this.stream) this.stream.getTracks().forEach((track) => track.stop());
      this.stream = null; this.video.srcObject = null; this.video.hidden = true;
      this.stopButton.hidden = true; this.startButton.disabled = false; this.startButton.hidden = false;
    }

    async startCamera() {
      if (!navigator.mediaDevices?.getUserMedia || !window.isSecureContext || typeof jsQR !== "function") {
        this.say("Camera scanning needs HTTPS and camera access. Use a USB scanner or paste the code.", true); return;
      }
      this.stopCamera(); const run = this.run; this.startButton.disabled = true;
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 } } });
        if (run !== this.run || document.hidden) { stream.getTracks().forEach((track) => track.stop()); return; }
        this.stream = stream; this.video.srcObject = stream; this.video.hidden = false; this.stopButton.hidden = false; this.startButton.hidden = true;
        await this.video.play();
        this.say("Point the camera at the clocking QR code.");
        const context = this.canvas.getContext("2d", { willReadFrequently: true });
        const capture = async () => {
          if (run !== this.run) return;
          try {
            if (this.video.readyState >= 2 && this.video.videoWidth) {
              this.canvas.width = Math.min(this.video.videoWidth, 960);
              this.canvas.height = Math.round(this.video.videoHeight * this.canvas.width / this.video.videoWidth);
              context.drawImage(this.video, 0, 0, this.canvas.width, this.canvas.height);
              const frame = context.getImageData(0, 0, this.canvas.width, this.canvas.height);
              const code = jsQR(frame.data, frame.width, frame.height);
              if (code) { this.stopCamera(); await this.record(code.data, "web_camera"); return; }
            }
            setTimeout(capture, 200);
          } catch { this.stopCamera(); this.say("The camera could not read the code. Try again or use a USB scanner.", true); }
        };
        void capture();
      } catch { if (run === this.run) { this.stopCamera(); this.say("Camera unavailable or permission denied. Use a USB scanner or paste the code.", true); } }
    }

    async record(raw, source) {
      if (this.busy) return;
      let parsed;
      try { parsed = window.QRClocking.parsePayload(raw); } catch (error) { this.say(error.message, true); return; }
      this.busy = true; this.startButton.disabled = true;
      const scanId = crypto.randomUUID();
      try {
        this.say("Sending the scan…");
        let claim;
        // A dropped connection retries with the same scan id, so the server never records it twice.
        for (let attempt = 0; ; attempt += 1) {
          try {
            claim = await this.call("POST", "/clocking/qr/claims", { entry_id: parsed.entry_id, token: parsed.token, scan_id: scanId, capture_source: source });
            break;
          } catch (error) { if (!(error instanceof TypeError) || attempt >= 3) throw error; await new Promise((r) => setTimeout(r, 2000)); }
        }
        if (claim.status !== "confirmed") await this.call("POST", `/clocking/qr/claims/${encodeURIComponent(claim.claim_id)}/confirm`, {});
        this.say(`Arrival recorded and confirmed at ${clockTime(claim.received_at)}. This is not an official result.`);
        this.root.dispatchEvent(new CustomEvent("arrival", { bubbles: true }));
      } catch (error) {
        this.say(error instanceof TypeError ? "Connection failed. Scan the same code again." : error.message, true);
      } finally {
        this.busy = false; this.startButton.disabled = false;
        void this.refresh();
      }
    }

    /* Scans made on the QR page before signing in, still waiting for this account. */
    async refresh() {
      let rows = [];
      try { rows = await this.call("GET", "/clocking/qr/claims/pending"); } catch { rows = []; }
      this.badge.hidden = !rows.length; this.badge.textContent = rows.length ? String(rows.length) : "";
      this.fab.setAttribute("aria-label", rows.length ? `Scan arrival (${rows.length} waiting to confirm)` : "Scan arrival");
      this.pending.replaceChildren(...rows.map((claim) => {
        const item = el("li");
        const text = el("span", "", `${claim.official_ring_number || "Scan"} · scanned ${clockTime(claim.received_at)}`);
        const button = el("button", "", "Confirm"); button.type = "button";
        button.addEventListener("click", async () => {
          button.disabled = true;
          try {
            await this.call("POST", `/clocking/qr/claims/${encodeURIComponent(claim.claim_id)}/confirm`, {});
            this.say(`Arrival confirmed with the scan time ${clockTime(claim.received_at)}.`); void this.refresh();
          } catch (error) { button.disabled = false; this.say(error.message, true); }
        });
        item.append(text, button);
        return item;
      }));
    }

    clear() {
      this.stopCamera(); this.root.hidden = true; this.backdrop.hidden = true; document.body.classList.remove("scan-open");
      this.pending.replaceChildren(); this.badge.hidden = true; this.say(""); this.input.value = "";
    }
  }
  window.QuickScan = QuickScan;
})();
