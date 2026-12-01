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

  class QuickScan {
    /* call(method, path, body) is the host page's signed-in JSON adapter. */
    constructor(root, call) {
      this.root = root; this.call = call; this.stream = null; this.run = 0; this.busy = false;
      root.classList.add("quick-scan");
      const head = el("div", "quick-scan-head");
      const text = el("div", "quick-scan-text");
      text.append(el("strong", "", "Pigeon arrived?"), el("small", "", "Scan its clocking QR. You are signed in, so it is confirmed straight away."));
      this.startButton = el("button", "quick-scan-start", "Scan arrival"); this.startButton.type = "button";
      head.append(text, this.startButton);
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
      root.replaceChildren(head, this.video, this.canvas, this.stopButton, manual, this.status, this.pending);

      this.startButton.addEventListener("click", () => this.startCamera());
      this.stopButton.addEventListener("click", () => this.stopCamera());
      this.form.addEventListener("submit", (event) => {
        event.preventDefault(); this.stopCamera();
        const raw = this.input.value; this.input.value = "";
        void this.record(raw, "usb_qr");
      });
      document.addEventListener("visibilitychange", () => { if (document.hidden) this.stopCamera(); });
    }

    say(text, error = false) { this.status.textContent = text; this.status.classList.toggle("error", error); }

    stopCamera() {
      this.run += 1;
      if (this.stream) this.stream.getTracks().forEach((track) => track.stop());
      this.stream = null; this.video.srcObject = null; this.video.hidden = true;
      this.stopButton.hidden = true; this.startButton.disabled = false;
    }

    async startCamera() {
      if (!navigator.mediaDevices?.getUserMedia || !window.isSecureContext || typeof jsQR !== "function") {
        this.say("Camera scanning needs HTTPS and camera access. Use a USB scanner or paste the code.", true); return;
      }
      this.stopCamera(); const run = this.run; this.startButton.disabled = true;
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 } } });
        if (run !== this.run || document.hidden) { stream.getTracks().forEach((track) => track.stop()); return; }
        this.stream = stream; this.video.srcObject = stream; this.video.hidden = false; this.stopButton.hidden = false;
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

    clear() { this.stopCamera(); this.pending.replaceChildren(); this.say(""); this.input.value = ""; }
  }
  window.QuickScan = QuickScan;
})();
