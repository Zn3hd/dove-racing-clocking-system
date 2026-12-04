"use strict";
/*
  Race schedule display shared by the admin and member pages: live countdowns,
  the public schedule-change history, and the race director's controls (start
  the race, reschedule) for directors who use the member page.

  Countdowns run on server time: each schedule response carries server_time, and
  the offset from the device clock is applied so a wrong phone clock cannot show
  a misleading countdown.
*/
(function () {
  const TZ = { timeZone: "Asia/Manila" };

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }
  function when(value) {
    return value ? new Date(value).toLocaleString("en-PH", { ...TZ, weekday: "short", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false }) + " PHT" : "not set";
  }
  function span(ms) {
    const total = Math.max(0, Math.floor(ms / 1000));
    const days = Math.floor(total / 86400);
    const hms = [Math.floor(total / 3600) % 24, Math.floor(total / 60) % 60, total % 60]
      .map(n => String(n).padStart(2, "0")).join(":");
    return (days ? days + " d " : "") + hms;
  }
  /* datetime-local values are in the device's time zone (PHT for club members). */
  function toInput(value) {
    if (!value) return "";
    const date = new Date(value);
    const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
    return local.toISOString().slice(0, 16);
  }
  function fromInput(value) {
    if (!value) return null;
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) throw new Error("Enter a valid date and time.");
    return date.toISOString();
  }

  /* Phase and label for a schedule at a given server time. */
  function phase(schedule, now) {
    if (!schedule || !schedule.scheduled_release_at || !schedule.scheduled_end_at) {
      return { kind: "unset", label: "Schedule not set", detail: "Set the release time and race end." };
    }
    const release = new Date(schedule.scheduled_release_at).getTime();
    const end = new Date(schedule.scheduled_end_at).getTime();
    if (schedule.status === "closed" || schedule.status === "finalized" || (schedule.status === "active" && now >= end)) {
      return { kind: "closed", label: "Clocking closed", detail: "Closed " + when(schedule.closed_at || schedule.scheduled_end_at) };
    }
    if (schedule.status === "active") {
      return { kind: "running", label: "Clocking closes in " + span(end - now), detail: "Race ends " + when(schedule.scheduled_end_at) };
    }
    if (now < release) {
      return { kind: "upcoming", label: "Release in " + span(release - now), detail: "Scheduled release " + when(schedule.scheduled_release_at) };
    }
    return { kind: "late", label: "Release due " + span(now - release) + " ago", detail: "Waiting for the race official to start the race" };
  }

  class Countdown {
    constructor(element) {
      this.element = element;
      this.schedule = null;
      this.offset = 0;
      this.timer = null;
      element.classList.add("race-countdown");
      element.setAttribute("role", "timer");
      this.label = el("strong", "race-countdown-label");
      this.detail = el("small", "race-countdown-detail");
      element.replaceChildren(this.label, this.detail);
    }
    set(schedule) {
      this.schedule = schedule || null;
      if (schedule && schedule.server_time) this.offset = new Date(schedule.server_time).getTime() - Date.now();
      this.tick();
      if (!this.timer) this.timer = setInterval(() => this.tick(), 1000);
    }
    tick() {
      const state = phase(this.schedule, Date.now() + this.offset);
      this.element.dataset.phase = state.kind;
      this.label.textContent = state.label;
      this.detail.textContent = state.detail;
      this.element.hidden = !this.schedule;
    }
    clear() {
      clearInterval(this.timer);
      this.timer = null;
      this.schedule = null;
      this.element.hidden = true;
    }
  }

  function describeChange(change) {
    const parts = [];
    if (change.race_status === "draft" && !change.previous_release_at && !change.previous_end_at) {
      parts.push("Schedule set: release " + when(change.new_release_at) + ", end " + when(change.new_end_at));
    } else {
      if (String(change.previous_release_at) !== String(change.new_release_at)) parts.push("Release " + when(change.previous_release_at) + " → " + when(change.new_release_at));
      if (String(change.previous_end_at) !== String(change.new_end_at)) parts.push("End " + when(change.previous_end_at) + " → " + when(change.new_end_at));
    }
    return parts.join(" · ");
  }

  function changeList(changes) {
    const list = el("ol", "schedule-changes");
    for (const change of changes || []) {
      const item = el("li");
      item.append(el("strong", "", describeChange(change)),
        el("small", "", (change.changed_by_name || "Club official") + " · " + when(change.changed_at) + (change.race_status === "active" ? " · during the race" : "")));
      if (change.reason) item.append(el("span", "schedule-reason", "Reason: " + change.reason));
      list.append(item);
    }
    if (!list.children.length) list.append(el("li", "muted", "No schedule changes."));
    return list;
  }

  /* Latest change after the draft stage, shown to everyone as a notice. */
  function latestNotice(schedule) {
    const change = (schedule?.changes || []).find(item => item.race_status !== "draft");
    if (!change) return null;
    const box = el("div", "schedule-notice");
    box.setAttribute("role", "status");
    box.append(el("strong", "", "Schedule changed"), el("span", "", describeChange(change)));
    if (change.reason) box.append(el("span", "", "Reason: " + change.reason));
    return box;
  }

  /* Reschedule form; `save` receives the PUT body. */
  function rescheduleForm(schedule, save, { requireReason = true, extendOnly = false } = {}) {
    const form = el("form", "schedule-form");
    const release = el("input"); release.type = "datetime-local"; release.required = true; release.name = "release";
    release.value = toInput(schedule.scheduled_release_at);
    const end = el("input"); end.type = "datetime-local"; end.required = true; end.name = "end";
    end.value = toInput(schedule.scheduled_end_at);
    if (extendOnly) { release.disabled = true; end.min = toInput(schedule.scheduled_end_at); }
    const reason = el("textarea"); reason.rows = 2; reason.maxLength = 1000; reason.name = "reason";
    if (requireReason) { reason.required = true; reason.minLength = 8; }
    const labelled = (text, input) => { const label = el("label", "", text); label.append(input); return label; };
    const grid = el("div", "schedule-form-grid");
    grid.append(labelled("Release date and time", release), labelled(extendOnly ? "New race end (later only)" : "Race end date and time", end));
    const submit = el("button", "primary", extendOnly ? "Extend race end" : "Save schedule");
    submit.type = "submit";
    const status = el("p", "field-help"); status.setAttribute("role", "status");
    form.append(grid, labelled(requireReason ? "Reason (shown to every member)" : "Reason (optional)", reason), submit, status);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      submit.disabled = true;
      status.textContent = "Saving…";
      try {
        await save({
          scheduled_release_at: extendOnly ? schedule.scheduled_release_at : fromInput(release.value),
          scheduled_end_at: fromInput(end.value),
          reason: reason.value.trim() || null,
        });
        status.textContent = "Saved.";
      } catch (error) { status.textContent = error.message; }
      finally { submit.disabled = false; }
    });
    return form;
  }

  /* Member-page panel for races the signed-in user directs. */
  class DirectorPanel {
    constructor(root, request) {
      this.root = root;
      this.request = request;
      this.countdowns = [];
      this.signature = "";
    }
    clear() {
      this.countdowns.forEach(c => c.clear());
      this.countdowns = [];
      this.signature = "";
      this.root.replaceChildren();
      this.root.hidden = true;
    }
    async refresh() {
      let races;
      try { races = await this.request("/races/directing"); } catch { return; }
      const live = races.filter(r => r.status !== "closed");
      if (!live.length) { this.clear(); return; }
      const details = await Promise.all(live.map(r => this.request("/races/" + encodeURIComponent(r.id) + "/schedule").catch(() => null)));
      const usable = details.filter(Boolean);
      const signature = JSON.stringify(usable.map(d => [d.race_id, d.status, d.scheduled_release_at, d.scheduled_end_at, d.can_start, d.changes.length]));
      if (signature === this.signature) {
        usable.forEach((d, i) => this.countdowns[i]?.set(d));
        return;
      }
      this.signature = signature;
      this.render(usable);
    }
    render(details) {
      this.countdowns.forEach(c => c.clear());
      this.countdowns = [];
      this.root.hidden = false;
      const heading = el("div", "section-title");
      heading.append(el("h2", "", "Races you direct"));
      this.root.replaceChildren(heading, el("p", "muted", "As race director you start the race at release and can reschedule. Every change is shown to all members with your reason."));
      for (const race of details) this.root.append(this.card(race));
    }
    card(race) {
      const card = el("article", "director-card");
      card.append(el("h3", "", race.race_name), el("p", "muted", "Status: " + race.status));
      const clock = el("div");
      const countdown = new Countdown(clock);
      countdown.set(race);
      this.countdowns.push(countdown);
      card.append(clock);
      const message = el("p", "field-help"); message.setAttribute("role", "status");
      if (race.status === "open") {
        const start = el("button", "primary director-start", "Start race now");
        start.type = "button";
        start.disabled = !race.can_start;
        card.append(start, el("p", "field-help", race.can_start
          ? "Press at the moment the pigeons are released. The server records the time."
          : "Available from " + when(race.start_window_opens_at) + " to " + when(race.start_window_closes_at) + ". If the release is delayed, reschedule first."));
        start.addEventListener("click", async () => {
          if (!await window.ConfirmDialog.ask({ title: "Start " + race.race_name + " now?", message: "The server records this moment as the release time. This cannot be undone.", confirmLabel: "Start race", danger: true })) return;
          start.disabled = true;
          message.textContent = "Starting…";
          try {
            await this.request("/races/" + encodeURIComponent(race.race_id) + "/activate", { method: "POST", body: "{}" });
            message.textContent = "Race started.";
            this.signature = "";
            await this.refresh();
          } catch (error) { message.textContent = error.message; start.disabled = false; }
        });
      }
      if (race.can_reschedule && ["draft", "open", "active"].includes(race.status)) {
        const box = el("details", "director-reschedule");
        box.append(el("summary", "", race.status === "active" ? "Extend the race end" : "Reschedule"));
        box.append(rescheduleForm(race, async (body) => {
          await this.request("/races/" + encodeURIComponent(race.race_id) + "/schedule", { method: "PUT", body: JSON.stringify(body) });
          this.signature = "";
          await this.refresh();
        }, { requireReason: race.status !== "draft", extendOnly: race.status === "active" }));
        card.append(box);
      }
      const history = el("details", "director-history");
      history.append(el("summary", "", "Schedule history"), changeList(race.changes));
      card.append(message, history);
      return card;
    }
  }

  window.RaceSchedule = { Countdown, DirectorPanel, changeList, latestNotice, rescheduleForm, toInput, fromInput, when, phase };
})();
