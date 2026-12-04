"use strict";
/* Club rings and the registration approval queue on the admin Race operations page.
   Uses the admin page's api(), post(), element(), message() and state. */
(() => {
  const host = document.getElementById("operations-view");
  const card = document.createElement("section");
  card.className = "operation-card rings-card";
  card.id = "rings-panel";
  card.innerHTML = `
    <h2>Club rings and registration requests</h2>
    <p class="field-help">Members and guests scan a ring label to register a pigeon, and request race entries. Approve or reject each request here.</p>
    <div id="reg-queue" class="reg-queue"></div>
    <details><summary>Create ring labels</summary>
      <form id="ring-batch" class="schedule-form">
        <div class="schedule-form-grid"><label>Ring number prefix<input name="prefix" required maxlength="40" placeholder="PH-26-"></label><label>First number<input name="start" type="number" min="0" value="1" required></label></div>
        <div class="schedule-form-grid"><label>How many (up to 100)<input name="count" type="number" min="1" max="100" value="20" required></label><label>Digits<input name="digits" type="number" min="1" max="8" value="4" required></label></div>
        <p class="field-help">Each ring gets a QR label with a secret code that is shown only now. Print the labels before closing them; a lost label can be re-issued.</p>
        <button class="primary" type="submit">Create rings and labels</button>
      </form>
    </details>
    <details><summary>Link an RFID chip to a ring</summary>
      <form id="ring-chip" class="schedule-form">
        <label>Ring label (scan with a USB QR scanner or paste)<input name="label" type="password" autocomplete="off" required maxlength="512"></label>
        <label>Chip ID (read with the club's RFID reader)<input name="uid" autocomplete="off" required maxlength="200"></label>
        <p class="field-help">Link the chip before the ring is registered to a pigeon; approval then assigns both.</p>
        <button class="outline" type="submit">Link chip</button>
      </form>
    </details>
    <details><summary>All club rings</summary><div id="ring-list" class="ring-list"></div></details>`;
  host.querySelector(".operations-grid").after(card);
  const get = (id) => document.getElementById(id);
  const fields = (form) => Object.fromEntries(new FormData(form));
  const when = (v) => v ? new Date(v).toLocaleString("en-PH", { timeZone: "Asia/Manila", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false }) : "";
  let urls = [];

  function showLabels(rings) {
    closeLabels();
    const sheet = element("div", "ring-label-sheet");
    sheet.id = "ring-label-sheet";
    const bar = element("div", "ring-label-bar");
    const print = element("button", "primary", "Print labels"); print.type = "button";
    const close = element("button", "outline", "Close (codes cannot be shown again)"); close.type = "button";
    bar.append(element("strong", "", `${rings.length} ring label(s)`), print, close);
    const grid = element("div", "ring-label-grid");
    for (const ring of rings) {
      const bytes = Uint8Array.from(atob(ring.qr_png_base64), (c) => c.charCodeAt(0));
      const url = URL.createObjectURL(new Blob([bytes], { type: "image/png" }));
      urls.push(url);
      const label = element("figure", "ring-label");
      const img = element("img"); img.src = url; img.alt = "QR label for ring " + ring.ring_number;
      label.append(img, element("figcaption", "", ring.ring_number));
      grid.append(label);
    }
    sheet.append(bar, grid);
    document.body.append(sheet);
    document.body.classList.add("printing-labels");
    print.addEventListener("click", () => window.print());
    close.addEventListener("click", async () => {
      if (await window.ConfirmDialog.ask({ title: "Close the labels?", message: "The codes cannot be shown again. Print the sheet first.", confirmLabel: "Close labels", danger: true })) closeLabels();
    });
  }
  function closeLabels() {
    get("ring-label-sheet")?.remove();
    document.body.classList.remove("printing-labels");
    urls.forEach((u) => URL.revokeObjectURL(u)); urls = [];
  }

  async function act(button, action) {
    button.disabled = true;
    try { await action(); } catch (error) { if (error.name !== "AbortError") message(error.message, true); }
    finally { button.disabled = false; }
  }

  function decisionButtons(kind, request) {
    const box = element("div", "location-tools");
    const approve = element("button", "primary small", "Approve"); approve.type = "button";
    const reject = element("button", "outline small", "Reject"); reject.type = "button";
    approve.addEventListener("click", () => act(approve, async () => {
      await post(`/registration-requests/${kind}/${request.id}/approve`, {}); message("Request approved."); await load();
    }));
    reject.addEventListener("click", () => act(reject, async () => {
      const answer = await window.ConfirmDialog.ask({ title: "Reject this request?", confirmLabel: "Reject", danger: true, reasonPrompt: "Reason (shown to the owner)" });
      if (!answer) return;
      const reason = answer.reason;
      await post(`/registration-requests/${kind}/${request.id}/reject`, { reason }); message("Request rejected."); await load();
    }));
    box.append(approve, reject);
    return box;
  }

  async function load() {
    if (!state.token) return;
    try {
      const [queue, rings] = await Promise.all([api("/registration-requests"), api("/rings")]);
      const box = get("reg-queue");
      box.replaceChildren();
      const pigeons = element("div");
      pigeons.append(element("h3", "", `Pigeon registrations waiting (${queue.pigeon_registrations.length})`));
      for (const r of queue.pigeon_registrations) {
        const row = element("div", "reg-row");
        row.append(element("strong", "", `${r.ring_number}${r.pigeon_name ? " · " + r.pigeon_name : ""}`),
          element("span", "field-help", `${r.owner_name} · ${r.loft_name}${r.loft_verified ? "" : " · loft NOT verified"}${r.rfid_uid ? " · chip linked" : " · no chip"} · ${when(r.requested_at)}`),
          decisionButtons("pigeons", r));
        pigeons.append(row);
      }
      const entries = element("div");
      entries.append(element("h3", "", `Race entries waiting (${queue.entry_requests.length})`));
      for (const r of queue.entry_requests) {
        const row = element("div", "reg-row");
        row.append(element("strong", "", `${r.race_name} · ${r.official_ring_number}`),
          element("span", "field-help", `${r.owner_name} (${r.owner_role}) · ${r.expected_method === "QR" ? "QR scan" : "RFID"} · ${when(r.requested_at)}`),
          decisionButtons("entries", r));
        entries.append(row);
      }
      box.append(pigeons, entries);
      const list = get("ring-list");
      list.replaceChildren();
      for (const ring of rings) {
        const row = element("div", "reg-row");
        const text = `${ring.status}${ring.rfid_uid ? " · chip " + ring.rfid_uid : ""}${ring.owner_name ? " · " + ring.owner_name : ""}`;
        row.append(element("strong", "", ring.ring_number), element("span", "field-help", text));
        if (ring.status !== "retired") {
          const relabel = element("button", "outline small", "New label"); relabel.type = "button";
          relabel.addEventListener("click", () => act(relabel, async () => {
            if (!await window.ConfirmDialog.ask({ title: `Issue a new label for ${ring.ring_number}?`, message: "The old label stops working at once.", confirmLabel: "Issue new label" })) return;
            showLabels([await post(`/rings/${ring.id}/label`, {})]);
          }));
          row.append(relabel);
        }
        list.append(row);
      }
      if (!rings.length) list.append(element("p", "field-help", "No club rings yet."));
    } catch (error) { if (error.name !== "AbortError") message(error.message, true); }
  }

  get("ring-batch").addEventListener("submit", (event) => {
    event.preventDefault();
    const form = event.currentTarget, value = fields(form);
    act(form.querySelector("button"), async () => {
      const result = await post("/rings/batches", { club_id: state.club?.id, prefix: value.prefix.trim(),
        start: Number(value.start), count: Number(value.count), digits: Number(value.digits) });
      showLabels(result.rings); await load();
    });
  });
  get("ring-chip").addEventListener("submit", (event) => {
    event.preventDefault();
    const form = event.currentTarget, value = fields(form);
    act(form.querySelector("button"), async () => {
      let code;
      try { code = JSON.parse(value.label).code; } catch { throw new Error("Scan or paste the full ring label."); }
      const ring = await post("/rings/lookup", { code });
      await post(`/rings/${ring.id}/rfid`, { uid: value.uid.trim() }, "PUT");
      form.reset(); message(`Chip linked to ring ${ring.ring_number}.`); await load();
    });
  });

  window.RingsAdmin = { load, clear() { closeLabels(); get("reg-queue").replaceChildren(); get("ring-list").replaceChildren(); } };
})();
