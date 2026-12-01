"use strict";
/*
  Race feed and direct messages, shared by the admin Live race page, the member
  Race day page and the QR clocking page. Text is always inserted as text, never
  as HTML. `call(method, path, body)` is supplied by the host page.
*/
(function () {
  const FEED_REFRESH_MS = 10000;
  const MESSAGE_REFRESH_MS = 15000;
  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }
  const time = (v) => new Date(v).toLocaleString("en-PH", { timeZone: "Asia/Manila", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false });
  const ROLE = { chairman: "Chairman", president: "President", member: "Member", guest: "Guest", admin: "Club official" };

  function composer(placeholder, max, send) {
    const form = el("form", "feed-compose");
    const box = el("textarea"); box.rows = 2; box.maxLength = max; box.placeholder = placeholder; box.required = true;
    const button = el("button", "primary", "Send"); button.type = "submit";
    const note = el("p", "field-help"); note.setAttribute("role", "status");
    form.append(box, button, note);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const body = box.value.trim();
      if (!body) return;
      button.disabled = true;
      try { await send(body); box.value = ""; note.textContent = ""; }
      catch (error) { note.textContent = error.message; }
      finally { button.disabled = false; }
    });
    box.addEventListener("keydown", (event) => { if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) form.requestSubmit(); });
    return form;
  }

  class RaceFeed {
    constructor(root, call) {
      this.root = root; this.call = call; this.raceId = ""; this.timer = null; this.version = 0; this.signature = "";
      root.classList.add("feed-panel");
      const head = el("div", "section-title"); head.append(el("h2", "", "Race feed"));
      this.status = el("p", "field-help"); this.status.setAttribute("role", "status");
      this.list = el("ol", "feed-list"); this.list.setAttribute("aria-live", "polite");
      this.compose = composer("Write to everyone in this race…", 1000, async (body) => {
        await this.call("POST", `/races/${encodeURIComponent(this.raceId)}/feed`, { body }); await this.load(true);
      });
      root.append(head, el("p", "field-help", "Visible to the club's officials, members and guests in this race. Comments never affect timing."), this.list, this.compose, this.status);
      root.hidden = true;
    }
    show(raceId) {
      if (!raceId) { this.clear(); return; }
      if (raceId === this.raceId) return;
      this.raceId = raceId; this.signature = ""; this.list.replaceChildren(); this.root.hidden = false;
      this.load(true);
    }
    async load(scroll = false) {
      const version = ++this.version, race = this.raceId;
      clearTimeout(this.timer);
      try {
        const data = await this.call("GET", `/races/${encodeURIComponent(race)}/feed`);
        if (version !== this.version || race !== this.raceId) return;
        const signature = JSON.stringify(data.posts.map((p) => [p.id, p.hidden]));
        if (signature !== this.signature) { this.signature = signature; this.render(data, scroll); }
        this.status.textContent = "";
      } catch (error) { if (error.name !== "AbortError" && version === this.version) this.status.textContent = "Feed unavailable: " + error.message; }
      finally { if (race === this.raceId && this.raceId) this.timer = setTimeout(() => this.load(), FEED_REFRESH_MS); }
    }
    render(data, scroll) {
      const nearBottom = this.list.scrollHeight - this.list.scrollTop - this.list.clientHeight < 60;
      this.list.replaceChildren();
      for (const post of data.posts) {
        const item = el("li", `feed-post feed-${post.kind}${post.mine ? " feed-mine" : ""}${post.hidden ? " feed-hidden" : ""}${post.topic ? " feed-topic-" + post.topic : ""}`);
        const meta = el("small", "feed-meta", post.kind === "system" ? `Race notice · ${time(post.created_at)}` :
          `${post.author_name || "Former member"}${post.author_role ? " · " + (ROLE[post.author_role] || post.author_role) : ""} · ${time(post.created_at)}`);
        item.append(meta, el("p", "feed-body", post.body));
        if (post.hidden) item.append(el("small", "feed-meta", "Hidden from members and guests" + (post.hidden_reason ? ": " + post.hidden_reason : "")));
        if (data.can_moderate && post.kind === "comment" && !post.hidden) {
          const hide = el("button", "outline small", "Hide"); hide.type = "button";
          hide.addEventListener("click", async () => {
            const reason = window.prompt("Reason for hiding this comment:");
            if (!reason) return;
            hide.disabled = true;
            try { await this.call("POST", `/races/${encodeURIComponent(this.raceId)}/feed/${encodeURIComponent(post.id)}/hide`, { reason }); await this.load(); }
            catch (error) { this.status.textContent = error.message; hide.disabled = false; }
          });
          item.append(hide);
        }
        this.list.append(item);
      }
      if (!data.posts.length) this.list.append(el("li", "feed-empty muted", "No posts yet. Say hello to the club."));
      if (scroll || nearBottom) this.list.scrollTop = this.list.scrollHeight;
    }
    clear() { clearTimeout(this.timer); this.version++; this.raceId = ""; this.signature = ""; this.list.replaceChildren(); this.root.hidden = true; }
  }

  const SVG = "http://www.w3.org/2000/svg";
  function icon(paths) {
    const svg = document.createElementNS(SVG, "svg");
    svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true");
    for (const d of paths) { const path = document.createElementNS(SVG, "path"); path.setAttribute("d", d); svg.append(path); }
    return svg;
  }
  const CHAT_ICON = ["M21 11.5a8.4 8.4 0 0 1-9 8.4 8.6 8.6 0 0 1-3.8-.9L3 21l1.9-5.1A8.4 8.4 0 1 1 21 11.5z"];
  const CLOSE_ICON = ["M18 6 6 18", "M6 6l12 12"];
  const BACK_ICON = ["M15 18l-6-6 6-6"];
  const SEND_ICON = ["M22 2 11 13", "M22 2 15 22l-4-9-9-4 20-7z"];
  const OPEN_REFRESH_MS = 5000;
  const initials = (name) => String(name || "?").trim().split(/\s+/).slice(0, 2).map((w) => w[0]).join("").toUpperCase();

  /* Floating chat: a launcher at the lower right with an unread badge, opening a
     chat window (full screen on phones) with contacts and a conversation. */
  class Chat {
    constructor(call) {
      this.call = call; this.contact = null; this.contactsList = []; this.timer = null; this.version = 0; this.open = false;
      this.launcher = el("button", "chat-launcher"); this.launcher.type = "button";
      this.launcher.setAttribute("aria-label", "Open messages"); this.launcher.setAttribute("aria-expanded", "false");
      this.badge = el("span", "chat-badge"); this.badge.hidden = true;
      this.launcher.append(icon(CHAT_ICON), this.badge);
      this.window = el("section", "chat-window"); this.window.hidden = true;
      this.window.setAttribute("role", "dialog"); this.window.setAttribute("aria-label", "Messages");
      const header = el("header", "chat-header");
      this.backButton = el("button", "chat-icon-button"); this.backButton.type = "button"; this.backButton.setAttribute("aria-label", "Back to contacts");
      this.backButton.append(icon(BACK_ICON)); this.backButton.hidden = true;
      this.heading = el("div", "chat-heading");
      this.title = el("strong", "", "Messages"); this.subtitle = el("small", "", "Private · officials cannot read other people's chats");
      this.heading.append(this.title, this.subtitle);
      const close = el("button", "chat-icon-button"); close.type = "button"; close.setAttribute("aria-label", "Close messages"); close.append(icon(CLOSE_ICON));
      header.append(this.backButton, this.heading, close);
      // Contacts view
      this.contactsView = el("div", "chat-contacts");
      this.search = el("input", "chat-search"); this.search.type = "search"; this.search.placeholder = "Search people";
      this.search.setAttribute("aria-label", "Search people");
      this.contacts = el("ul", "chat-contact-list");
      this.contactsView.append(this.search, this.contacts);
      // Conversation view
      this.threadView = el("div", "chat-thread"); this.threadView.hidden = true;
      this.messages = el("ol", "chat-messages"); this.messages.setAttribute("aria-live", "polite");
      const form = el("form", "chat-compose");
      this.input = el("textarea"); this.input.rows = 1; this.input.maxLength = 2000; this.input.placeholder = "Message…";
      this.input.setAttribute("aria-label", "Message");
      this.sendButton = el("button", "chat-send"); this.sendButton.type = "submit"; this.sendButton.setAttribute("aria-label", "Send"); this.sendButton.append(icon(SEND_ICON));
      form.append(this.input, this.sendButton);
      this.note = el("p", "chat-note"); this.note.setAttribute("role", "status");
      this.threadView.append(this.messages, this.note, form);
      this.window.append(header, this.contactsView, this.threadView);
      document.body.append(this.launcher, this.window);
      this.launcher.hidden = true;

      this.launcher.addEventListener("click", () => this.toggle(true));
      close.addEventListener("click", () => this.toggle(false));
      this.backButton.addEventListener("click", () => this.showContacts());
      this.search.addEventListener("input", () => this.renderContacts());
      this.window.addEventListener("keydown", (event) => { if (event.key === "Escape") this.toggle(false); });
      this.input.addEventListener("input", () => { this.input.style.height = "auto"; this.input.style.height = Math.min(this.input.scrollHeight, 120) + "px"; });
      this.input.addEventListener("keydown", (event) => {
        if (event.key === "Enter" && !event.shiftKey && !window.matchMedia("(pointer: coarse)").matches) { event.preventDefault(); form.requestSubmit(); }
      });
      form.addEventListener("submit", (event) => { event.preventDefault(); this.send(); });
    }

    /* Signed in: show the launcher and keep the unread count fresh. */
    refresh() { this.launcher.hidden = false; this.poll(); }

    async poll() {
      const version = ++this.version;
      clearTimeout(this.timer);
      try {
        if (this.open && this.contact) await this.loadThread(false);
        else if (this.open) await this.loadContacts();
        else this.setUnread((await this.call("GET", "/messages/unread")).unread);
      } catch (error) { if (error.name !== "AbortError" && this.open) this.note.textContent = error.message; }
      finally { if (version === this.version && !this.launcher.hidden) this.timer = setTimeout(() => this.poll(), this.open ? OPEN_REFRESH_MS : MESSAGE_REFRESH_MS); }
    }

    setUnread(count) {
      this.badge.hidden = !count;
      this.badge.textContent = count > 99 ? "99+" : String(count);
      this.launcher.setAttribute("aria-label", count ? `Open messages, ${count} unread` : "Open messages");
    }

    toggle(open) {
      this.open = open;
      this.window.hidden = !open;
      this.launcher.setAttribute("aria-expanded", String(open));
      document.body.classList.toggle("chat-open", open);
      if (open) { this.contact ? this.input.focus() : this.search.focus(); }
      else if (!this.launcher.hidden) this.launcher.focus();
      if (!this.launcher.hidden) this.poll();
    }

    async loadContacts() {
      this.contactsList = await this.call("GET", "/messages/contacts");
      this.setUnread(this.contactsList.reduce((sum, c) => sum + Number(c.unread || 0), 0));
      this.renderContacts();
    }

    renderContacts() {
      const term = this.search.value.trim().toLowerCase();
      const list = this.contactsList.filter((c) => !term || c.full_name.toLowerCase().includes(term));
      this.contacts.replaceChildren();
      for (const contact of list) {
        const item = el("li");
        const button = el("button", "chat-contact"); button.type = "button";
        const text = el("span", "chat-contact-text");
        text.append(el("strong", "", contact.full_name), el("small", "", ROLE[contact.role] || contact.role));
        button.append(el("span", "chat-avatar", initials(contact.full_name)), text);
        if (Number(contact.unread)) button.append(el("span", "chat-badge chat-badge-inline", String(contact.unread)));
        else if (contact.last_message_at) button.append(el("small", "chat-when", time(contact.last_message_at)));
        button.addEventListener("click", () => this.openThread(contact));
        item.append(button);
        this.contacts.append(item);
      }
      if (!list.length) this.contacts.append(el("li", "chat-empty", term ? "No one matches." : "No one to message yet."));
    }

    showContacts() {
      this.contact = null;
      this.threadView.hidden = true; this.contactsView.hidden = false; this.backButton.hidden = true;
      this.title.textContent = "Messages"; this.subtitle.textContent = "Private · officials cannot read other people's chats";
      this.poll(); this.search.focus();
    }

    async openThread(contact) {
      this.contact = contact;
      this.contactsView.hidden = true; this.threadView.hidden = false; this.backButton.hidden = false;
      this.title.textContent = contact.full_name; this.subtitle.textContent = ROLE[contact.role] || contact.role || "";
      this.messages.replaceChildren(el("li", "chat-empty", "Loading…"));
      this.note.textContent = "";
      await this.loadThread(true);
      this.input.focus();
      this.poll();
    }

    async loadThread(scroll) {
      const contact = this.contact;
      const data = await this.call("GET", `/messages/with/${encodeURIComponent(contact.id)}`);
      if (this.contact?.id !== contact.id) return;
      const nearBottom = this.messages.scrollHeight - this.messages.scrollTop - this.messages.clientHeight < 60;
      this.messages.replaceChildren();
      let day = "";
      for (const m of data.messages) {
        const label = new Date(m.created_at).toLocaleDateString("en-PH", { timeZone: "Asia/Manila", weekday: "short", month: "short", day: "numeric" });
        if (label !== day) { day = label; this.messages.append(el("li", "chat-day", label)); }
        const item = el("li", m.mine ? "chat-bubble chat-mine" : "chat-bubble chat-theirs");
        const clock = new Date(m.created_at).toLocaleTimeString("en-PH", { timeZone: "Asia/Manila", hour: "2-digit", minute: "2-digit", hour12: false });
        item.append(el("p", "", m.body), el("small", "", clock + (m.mine ? (m.read ? " · Seen" : " · Sent") : "")));
        this.messages.append(item);
      }
      if (!data.messages.length) this.messages.append(el("li", "chat-empty", `Say hello to ${data.contact.full_name}.`));
      if (scroll || nearBottom) this.messages.scrollTop = this.messages.scrollHeight;
      // Opening the conversation marked it read; refresh the badge.
      this.call("GET", "/messages/unread").then((r) => this.setUnread(r.unread)).catch(() => {});
    }

    async send() {
      const body = this.input.value.trim();
      if (!body || !this.contact) return;
      this.sendButton.disabled = true;
      try {
        await this.call("POST", `/messages/with/${encodeURIComponent(this.contact.id)}`, { body });
        this.input.value = ""; this.input.style.height = "auto"; this.note.textContent = "";
        await this.loadThread(true);
      } catch (error) { this.note.textContent = error.message; }
      finally { this.sendButton.disabled = false; this.input.focus(); }
    }

    clear() {
      clearTimeout(this.timer); this.version++;
      this.launcher.hidden = true; this.toggle(false); this.setUnread(0);
      this.contact = null; this.contactsList = []; this.contacts.replaceChildren(); this.messages.replaceChildren();
      this.threadView.hidden = true; this.contactsView.hidden = false; this.backButton.hidden = true; this.search.value = "";
      clearTimeout(this.timer);
    }
  }

  window.FeedMessages = { RaceFeed, Chat };
})();
