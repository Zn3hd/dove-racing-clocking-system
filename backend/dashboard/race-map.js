"use strict";
/*
  Race map, podium and loft profiles, shared by the admin Live race page and the
  member Race day page. Data comes from GET /races/{id}/map and
  GET /lofts/{id}/profile; loft photos are fetched with the bearer token and shown
  through blob: URLs. Markers and lines are drawn locally by Leaflet; the only
  outside requests are OpenStreetMap background tiles for the area in view.
*/
(function () {
  const REFRESH_MS = 15000;
  const PLACE = { 1: "1st", 2: "2nd", 3: "3rd" };
  const MEDAL = { 1: "gold", 2: "silver", 3: "bronze" };

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }
  function km(meters) {
    if (meters == null) return "—";
    return meters >= 1000 ? (meters / 1000).toFixed(meters >= 100000 ? 1 : 3) + " km" : Math.round(meters) + " m";
  }
  function speed(value, unit) {
    return value == null ? "—" : Number(value).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " " + (unit || "m/min");
  }
  function clock(value) {
    return value ? new Date(value).toLocaleString("en-PH", { timeZone: "Asia/Manila", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }) + " PHT" : "—";
  }
  function day(value) {
    return value ? new Date(value).toLocaleDateString("en-PH", { timeZone: "Asia/Manila", year: "numeric", month: "short", day: "numeric" }) : "—";
  }

  /* How trustworthy the saved loft position is. Accuracy is what the phone reported. */
  function locationQuality(loft) {
    const accuracy = loft.gps_accuracy_m;
    if (loft.coordinate_source === "browser_gps") {
      if (accuracy == null) return { level: "fair", text: "Phone GPS" };
      const rounded = "±" + Math.round(accuracy) + " m";
      if (accuracy <= 30) return { level: "good", text: "Phone GPS " + rounded };
      if (accuracy <= 100) return { level: "fair", text: "Phone GPS " + rounded };
      return { level: "poor", text: "Low GPS accuracy " + rounded + " · recheck at the loft" };
    }
    if (loft.coordinate_source === "town_reference") return { level: "poor", text: "Town reference only, not the loft" };
    return { level: "fair", text: "Coordinates entered by hand" };
  }

  /* Podium: avatars (loft photo or initials) with medal rings, a crown on 1st and stepped blocks. */
  function buildPodium(rows, { unit, onLoft, photo } = {}) {
    const list = el("ol", "race-podium");
    list.setAttribute("aria-label", "Top three");
    for (const row of rows.slice(0, 3)) {
      const medal = MEDAL[row.rank] || "bronze";
      const card = el("li", "podium-card podium-" + medal);
      const crown = el("span", "podium-crown");
      if (row.rank === 1) {
        const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        svg.setAttribute("viewBox", "0 0 26 20"); svg.setAttribute("aria-hidden", "true");
        const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
        path.setAttribute("d", "M2 18 4 5l5 6 4-9 4 9 5-6 2 13z"); svg.append(path); crown.append(svg);
      }
      const avatar = el("span", "podium-avatar", String(row.owner_name || "?").trim().split(/\s+/).slice(0, 2).map((w) => w[0]).join("").toUpperCase());
      if (photo && row.loft_id) photo(row.loft_id, avatar);
      const name = el("strong", "podium-name", row.owner_name);
      const detail = onLoft && row.loft_id ? el("button", "podium-loft", (row.loft_name || "Loft") + " · " + row.official_ring_number) : el("span", "podium-loft", row.official_ring_number);
      if (onLoft && row.loft_id) { detail.type = "button"; detail.addEventListener("click", () => onLoft(row.loft_id)); }
      const fast = el("span", "podium-speed", (row.simulated ? "Test · " : "") + speed(row.display_speed, unit));
      const block = el("span", "podium-block", row.rank);
      block.setAttribute("aria-label", PLACE[row.rank] || "#" + row.rank);
      card.append(crown, avatar, name, detail, fast, block);
      list.append(card);
    }
    return list;
  }

  class RaceMap {
    constructor(root, options) {
      this.root = root;
      this.token = options.token;
      this.version = 0;
      this.raceId = "";
      this.lastLoad = 0;
      this.data = null;
      this.map = null;
      this.layer = null;
      this.tilesFailed = false;
      this.photoUrls = [];
      this.showPodium = !options || options.showPodium !== false;
      this.build();
    }

    build() {
      this.root.classList.add("race-map-panel");
      this.root.replaceChildren();
      const head = el("div", "race-map-head");
      const titles = el("div");
      titles.append(el("h2", "", "Podium and race map"), el("p", "muted", "Top three by speed, the release point and every loft in this race. Provisional until the club finalizes results."));
      this.status = el("span", "race-map-status", "");
      this.status.setAttribute("role", "status");
      head.append(titles, this.status);

      this.winner = el("div", "race-winner");
      this.winner.hidden = true;
      this.podium = el("ol", "race-podium");
      this.podium.setAttribute("aria-label", "Top three");
      this.guestPodium = el("div", "race-guest-podium");

      const mapWrap = el("div", "race-map-wrap");
      this.canvas = el("div", "race-map-canvas");
      this.canvas.setAttribute("role", "img");
      this.canvas.setAttribute("aria-label", "Map of the release point and loft locations");
      this.mapNote = el("p", "race-map-note muted", "");
      this.mapNote.hidden = true;
      const legend = el("ul", "race-map-legend");
      for (const [cls, label] of [["release", "Release point"], ["gold", "1st"], ["silver", "2nd"], ["bronze", "3rd"], ["arrived", "Arrived"], ["waiting", "Not yet arrived"]]) {
        const item = el("li");
        item.append(el("span", "legend-dot legend-" + cls), document.createTextNode(label));
        legend.append(item);
      }
      mapWrap.append(this.canvas, this.mapNote, legend);

      const listBox = el("details", "race-loft-list");
      this.listSummary = el("summary", "", "All lofts");
      this.list = el("div", "race-loft-rows");
      listBox.append(this.listSummary, this.list);

      this.root.append(head, this.winner, this.podium, this.guestPodium, mapWrap, listBox);
      this.dialog = this.buildDialog();
      document.body.append(this.dialog);
    }

    buildDialog() {
      const dialog = el("dialog", "loft-dialog");
      dialog.setAttribute("aria-labelledby", "loft-dialog-title");
      const form = el("form");
      form.method = "dialog";
      const heading = el("div", "dialog-heading");
      this.profileTitle = el("h2", "", "Loft profile");
      this.profileTitle.id = "loft-dialog-title";
      const close = el("button", "close-dialog", "×");
      close.type = "submit";
      close.setAttribute("aria-label", "Close");
      heading.append(this.profileTitle, close);
      this.profileBody = el("div", "loft-profile");
      form.append(heading, this.profileBody);
      dialog.append(form);
      dialog.addEventListener("close", () => this.releasePhotos());
      return dialog;
    }

    async request(path, options = {}) {
      const token = this.token();
      const response = await fetch(path, { ...options, cache: "no-store", credentials: "omit",
        headers: { ...(options.headers || {}), ...(token ? { Authorization: "Bearer " + token } : {}) } });
      if (!response.ok) {
        let detail = (window.HumanError ? HumanError.forStatus(response.status) : "Request failed (" + response.status + ")");
        try { const body = await response.json(); if (typeof body.detail === "string") detail = body.detail; } catch { /* keep status text */ }
        const error = new Error(detail);
        error.status = response.status;
        throw error;
      }
      return response;
    }

    /* Called on every page refresh; reloads at most every 15 seconds per race. */
    update(raceId) {
      if (!raceId) { this.clear(); return; }
      if (raceId === this.raceId && Date.now() - this.lastLoad < REFRESH_MS) return;
      this.load(raceId);
    }

    async load(raceId) {
      const version = ++this.version;
      if (raceId !== this.raceId) {
        this.raceId = raceId;
        this.data = null;
        this.status.textContent = "Loading map…";
      }
      this.lastLoad = Date.now();
      this.root.hidden = false;
      try {
        const data = await (await this.request("/races/" + encodeURIComponent(raceId) + "/map")).json();
        if (version !== this.version) return;
        if (!data || !data.race || !data.podium || !Array.isArray(data.lofts)) throw new Error("unexpected response");
        this.data = data;
        this.render(data);
        this.status.textContent = "Updated " + (window.PHTime ? PHTime.clock() : new Date().toLocaleTimeString());
      } catch (error) {
        if (version !== this.version) return;
        this.status.textContent = "Map unavailable: " + error.message;
      }
    }

    clear() {
      this.version += 1;
      this.raceId = "";
      this.data = null;
      this.root.hidden = true;
      this.podium.replaceChildren();
      this.guestPodium.replaceChildren();
      this.list.replaceChildren();
      this.winner.hidden = true;
      if (this.layer) this.layer.clearLayers();
      if (this.dialog.open) this.dialog.close();
    }

    render(data) {
      this.renderPodium(data);
      this.renderMap(data);
      this.renderList(data);
    }

    renderPodium(data) {
      const podium = data.podium;
      const unit = data.race.speed_unit;
      const leader = podium.leader;
      const show = this.showPodium;
      this.winner.hidden = !leader || !show || !podium.race_finished;
      this.winner.classList.toggle("is-final", podium.race_finished);
      if (leader) {
        const label = el("span", "race-winner-label", (leader.simulated ? "Test · " : "") + podium.leader_label);
        const name = el("strong", "", leader.owner_name);
        const who = el("span", "", leader.official_ring_number + " · " + (leader.loft_name || "Loft"));
        const fast = el("span", "race-winner-speed", speed(leader.display_speed, unit));
        this.winner.replaceChildren(label, name, who, fast);
      }
      const photos = new Set(data.lofts.filter((l) => l.has_photo).map((l) => String(l.loft_id)));
      const options = { unit, onLoft: (id) => this.openProfile(id), photo: (id, holder) => {
        if (photos.has(String(id))) this.loadPhoto(id, holder, true);
      } };
      const main = podium.boards.combined || podium.boards.member || [];
      const board = buildPodium(main, options);
      if (!main.length) board.append(el("li", "race-podium-empty", data.race.release_at ? "No ranked arrivals yet." : "The race has not been released."));
      this.podium.replaceWith(board); this.podium = board; this.podium.hidden = !show;
      const guests = data.race.ranking_mode === "separate" ? (podium.boards.guest || []) : [];
      this.guestPodium.replaceChildren();
      this.guestPodium.hidden = !show || !guests.length;
      if (guests.length) this.guestPodium.append(el("h3", "", "Guest leaderboard"), buildPodium(guests, options));
    }

    /* Map tab shown after being hidden: Leaflet needs its size again. */
    resize() { if (this.map && this.data) this.renderMap(this.data); }

    ensureMap() {
      if (this.map || !window.L) return this.map;
      this.map = L.map(this.canvas, { scrollWheelZoom: false, attributionControl: true });
      const tiles = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        // The dashboard sends no Referer by default; OpenStreetMap requires one for tiles.
        referrerPolicy: "strict-origin-when-cross-origin",
        attribution: "© OpenStreetMap contributors",
      });
      tiles.on("tileerror", () => {
        if (this.tilesFailed) return;
        this.tilesFailed = true;
        this.mapNote.textContent = "Map background could not load. Release and loft positions are still drawn to scale.";
        this.mapNote.hidden = false;
      });
      tiles.addTo(this.map);
      this.layer = L.layerGroup().addTo(this.map);
      return this.map;
    }

    renderMap(data) {
      const map = this.ensureMap();
      if (!map) {
        this.mapNote.textContent = "The map library did not load.";
        this.mapNote.hidden = false;
        return;
      }
      this.layer.clearLayers();
      const release = [data.race.release_latitude, data.race.release_longitude];
      const points = [release];
      const ordered = [...data.lofts].sort((a, b) => (b.best_rank ? 4 - Math.min(b.best_rank, 4) : 0) - (a.best_rank ? 4 - Math.min(a.best_rank, 4) : 0));
      for (const loft of ordered) {
        const position = [loft.latitude, loft.longitude];
        points.push(position);
        const medal = loft.best_rank && loft.best_rank <= 3 && loft.best_leaderboard !== "guest" ? MEDAL[loft.best_rank] : null;
        const state = medal || (loft.arrived ? "arrived" : "waiting");
        L.polyline([release, position], { className: "race-line race-line-" + state, weight: medal ? 3 : 1.5, interactive: false }).addTo(this.layer);
        const marker = L.marker(position, {
          icon: L.divIcon({ className: "loft-pin loft-pin-" + state, html: "<span>" + (medal ? loft.best_rank : "") + "</span>", iconSize: medal ? [30, 30] : [18, 18] }),
          title: loft.loft_name, alt: loft.loft_name, keyboard: true, riseOnHover: true,
          zIndexOffset: medal ? 1000 - loft.best_rank * 100 : 0,
        });
        // Leaflet renders string tooltips as HTML; loft names are user-typed, so pass a text-only element.
        const tooltip = document.createElement("span");
        tooltip.textContent = loft.loft_name + " · " + km(loft.distance_meters) + (loft.best_rank ? " · best #" + loft.best_rank : "");
        marker.bindTooltip(tooltip, { direction: "top", offset: [0, -10] });
        marker.on("click keypress", () => this.openProfile(loft.loft_id));
        marker.addTo(this.layer);
      }
      L.marker(release, {
        icon: L.divIcon({ className: "release-pin", html: "<span>R</span>", iconSize: [30, 30] }),
        title: "Release point", alt: "Release point", zIndexOffset: 2000,
      }).bindTooltip("Release point", { direction: "top", offset: [0, -12] }).addTo(this.layer);
      map.invalidateSize();
      if (points.length > 1) map.fitBounds(L.latLngBounds(points), { padding: [28, 28], maxZoom: 15 });
      else map.setView(release, 12);
    }

    renderList(data) {
      this.listSummary.textContent = "All lofts (" + data.lofts.length + ")";
      const rows = [...data.lofts].sort((a, b) => a.distance_meters - b.distance_meters);
      this.list.replaceChildren();
      for (const loft of rows) {
        const row = el("button", "race-loft-row");
        row.type = "button";
        const name = el("span", "race-loft-name");
        name.append(el("strong", "", loft.loft_name), el("small", "", loft.owner_name));
        const quality = locationQuality(loft);
        row.append(name, el("span", "", km(loft.distance_meters)),
          el("span", "", loft.arrived + " / " + loft.entries + " arrived"),
          el("span", "", loft.best_rank ? "Best #" + loft.best_rank : "—"),
          el("span", "location-badge location-" + quality.level, quality.text));
        row.addEventListener("click", () => this.openProfile(loft.loft_id));
        this.list.append(row);
      }
    }

    releasePhotos() {
      for (const url of this.photoUrls) URL.revokeObjectURL(url);
      this.photoUrls = [];
    }

    async openProfile(loftId) {
      this.profileTitle.textContent = "Loft profile";
      this.profileBody.replaceChildren(el("p", "muted", "Loading loft…"));
      if (!this.dialog.open) this.dialog.showModal();
      try {
        const query = this.raceId ? "?race_id=" + encodeURIComponent(this.raceId) : "";
        const profile = await (await this.request("/lofts/" + encodeURIComponent(loftId) + "/profile" + query)).json();
        this.renderProfile(profile);
      } catch (error) {
        this.profileBody.replaceChildren(el("p", "error", "Could not load this loft: " + error.message));
      }
    }

    renderProfile(p) {
      this.releasePhotos();
      this.profileTitle.textContent = p.loft_name;
      const body = this.profileBody;
      body.replaceChildren();

      const top = el("section", "loft-top");
      const photo = el("div", "loft-photo" + (p.has_photo ? "" : " is-empty"));
      photo.append(el("span", "loft-photo-empty", p.has_photo ? "Loading photo…" : "No photo yet"));
      const facts = el("div", "loft-facts");
      facts.append(el("p", "loft-owner", p.owner_name + (p.is_own_loft ? " (you)" : "")));
      if (p.address) facts.append(el("p", "muted", p.address));
      const quality = locationQuality(p);
      const badges = el("div", "loft-badges");
      badges.append(el("span", "location-badge location-" + quality.level, quality.text),
        el("span", "location-badge " + (p.verified ? "location-good" : "location-poor"), p.verified ? "Verified by club " + day(p.verified_at) : "Not verified by club"));
      facts.append(badges, el("p", "loft-coords", p.latitude.toFixed(6) + ", " + p.longitude.toFixed(6)));
      if (p.gps_captured_at) facts.append(el("small", "muted", "GPS captured " + clock(p.gps_captured_at)));
      top.append(photo, facts);
      body.append(top);
      if (p.has_photo) this.loadPhoto(p.loft_id, photo);
      if (p.can_edit_photo) body.append(this.photoControls(p));

      const summary = el("section", "loft-summary");
      for (const [label, value] of [["Races", p.summary.races], ["Wins", p.summary.wins], ["Top-3 finishes", p.summary.top_three_finishes], ["Best rank", p.summary.best_rank ? "#" + p.summary.best_rank : "—"]]) {
        const box = el("div");
        box.append(el("strong", "", value), el("small", "", label));
        summary.append(box);
      }
      body.append(summary);

      if (p.race) {
        const race = el("section", "loft-race");
        race.append(el("h3", "", p.race.race_name), el("p", "muted", "Distance from release " + km(p.race.distance_meters)));
        const list = el("ul", "loft-pigeons");
        for (const bird of p.race.pigeons) {
          const item = el("li", bird.rank && bird.rank <= 3 && bird.leaderboard !== "guest" ? "podium-" + MEDAL[bird.rank] : "");
          const id = el("span");
          id.append(el("strong", "", bird.official_ring_number), el("small", "", bird.arrived ? clock(bird.arrival_at) : "Not arrived"));
          const result = el("span", "loft-pigeon-result");
          result.append(el("strong", "", bird.rank ? (bird.simulated ? "Test #" : "#") + bird.rank : bird.arrived ? (bird.qualifying_status === "below_minimum" ? "Too slow to rank" : "Unranked") : "—"),
            el("small", "", bird.arrived ? speed(bird.display_speed, p.race.speed_unit) : ""));
          item.append(id, result);
          list.append(item);
        }
        if (!p.race.pigeons.length) list.append(el("li", "muted", "No pigeons from this loft in this race."));
        race.append(list);
        body.append(race);
      }

      const history = el("section", "loft-history");
      history.append(el("h3", "", "Race history"));
      if (!p.history.length) history.append(el("p", "muted", "No released races yet."));
      const table = el("ul", "loft-history-rows");
      for (const race of p.history) {
        const item = el("li", race.won ? "is-win" : "");
        const name = el("span");
        name.append(el("strong", "", race.race_name), el("small", "", day(race.release_at) + " · " + race.arrived + "/" + race.entries + " arrived"));
        const result = el("span", "loft-pigeon-result");
        result.append(el("strong", "", race.won ? "Winner" : race.best_rank ? "Best #" + race.best_rank : "—"),
          el("small", "", race.best_speed == null ? "" : speed(race.best_speed, race.speed_unit)));
        item.append(name, result);
        table.append(item);
      }
      history.append(table, el("p", "muted loft-note", "Results are provisional until the club finalizes them."));
      body.append(history);
    }

    async loadPhoto(loftId, holder, avatar = false) {
      try {
        let url;
        if (avatar) {
          // Avatars are cached for the session; profile photos are released when the profile closes.
          this.avatarUrls = this.avatarUrls || new Map();
          if (!this.avatarUrls.has(loftId)) this.avatarUrls.set(loftId, this.request("/lofts/" + encodeURIComponent(loftId) + "/photo")
            .then((r) => r.blob()).then((b) => URL.createObjectURL(b)).catch(() => null));
          url = await this.avatarUrls.get(loftId);
          if (!url) return;
        } else {
          const blob = await (await this.request("/lofts/" + encodeURIComponent(loftId) + "/photo")).blob();
          url = URL.createObjectURL(blob);
          this.photoUrls.push(url);
        }
        const img = el("img");
        img.alt = "Loft photo";
        img.src = url;
        holder.replaceChildren(img);
      } catch {
        if (!avatar) holder.replaceChildren(el("span", "loft-photo-empty", "Photo unavailable"));
      }
    }

    photoControls(p) {
      const box = el("div", "loft-photo-controls");
      const label = el("label", "outline-button", p.has_photo ? "Change photo" : "Add loft photo");
      const input = el("input");
      input.type = "file";
      input.accept = "image/jpeg,image/png,image/webp";
      input.className = "visually-hidden";
      label.append(input);
      const message = el("span", "muted", "JPEG, PNG or WebP up to 10 MB. Location data inside the photo is removed.");
      message.setAttribute("role", "status");
      box.append(label);
      input.addEventListener("change", async () => {
        const file = input.files[0];
        if (!file) return;
        message.textContent = "Uploading…";
        try {
          await this.request("/lofts/" + encodeURIComponent(p.loft_id) + "/photo", { method: "PUT", headers: { "Content-Type": file.type }, body: file });
          await this.openProfile(p.loft_id);
          this.lastLoad = 0;
        } catch (error) { message.textContent = "Upload failed: " + error.message; }
      });
      if (p.has_photo) {
        const remove = el("button", "outline", "Remove photo");
        remove.type = "button";
        remove.addEventListener("click", async () => {
          message.textContent = "Removing…";
          try {
            await this.request("/lofts/" + encodeURIComponent(p.loft_id) + "/photo", { method: "DELETE" });
            await this.openProfile(p.loft_id);
          } catch (error) { message.textContent = "Could not remove: " + error.message; }
        });
        box.append(remove);
      }
      box.append(message);
      return box;
    }
  }

  window.RaceMap = { create: (root, options) => new RaceMap(root, options), buildPodium };
})();
