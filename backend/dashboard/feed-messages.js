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

  class Messages {
    constructor(root, call) {
      this.root = root; this.call = call; this.contact = null; this.timer = null; this.version = 0;
      root.classList.add("messages-panel");
      const head = el("div", "section-title");
      this.title = el("h2", "", "Messages");
      head.append(this.title);
      this.contacts = el("ul", "message-contacts");
      this.thread = el("section", "message-thread"); this.thread.hidden = true;
      this.back = el("button", "outline small", "← All contacts"); this.back.type = "button";
      this.threadTitle = el("h3", "");
      this.messages = el("ol", "message-list"); this.messages.setAttribute("aria-live", "polite");
      this.compose = composer("Write a private message…", 2000, async (body) => {
        await this.call("POST", `/messages/with/${encodeURIComponent(this.contact.id)}`, { body }); await this.openThread(this.contact);
      });
      this.thread.append(this.back, this.threadTitle, this.messages, this.compose);
      this.status = el("p", "field-help"); this.status.setAttribute("role", "status");
      root.append(head, el("p", "field-help", "Private between you and the other person. Club officials cannot read other people's messages."), this.contacts, this.thread, this.status);
      this.back.addEventListener("click", () => { this.contact = null; this.thread.hidden = true; this.contacts.hidden = false; this.refresh(); });
    }
    async refresh() {
      const version = ++this.version;
      clearTimeout(this.timer);
      try {
        if (this.contact) await this.openThread(this.contact, false);
        else {
          const list = await this.call("GET", "/messages/contacts");
          if (version !== this.version) return;
          this.renderContacts(list);
        }
        this.status.textContent = "";
      } catch (error) { if (error.name !== "AbortError") this.status.textContent = "Messages unavailable: " + error.message; }
      finally { if (version === this.version) this.timer = setTimeout(() => this.refresh(), MESSAGE_REFRESH_MS); }
    }
    renderContacts(list) {
      const unread = list.reduce((sum, c) => sum + Number(c.unread || 0), 0);
      this.title.textContent = unread ? `Messages (${unread} new)` : "Messages";
      this.contacts.replaceChildren();
      for (const contact of list) {
        const item = el("li");
        const button = el("button", "message-contact"); button.type = "button";
        button.append(el("strong", "", contact.full_name), el("small", "", ROLE[contact.role] || contact.role));
        if (Number(contact.unread)) button.append(el("span", "message-unread", `${contact.unread} new`));
        else if (contact.last_message_at) button.append(el("small", "", time(contact.last_message_at)));
        button.addEventListener("click", () => this.openThread(contact));
        item.append(button);
        this.contacts.append(item);
      }
      if (!list.length) this.contacts.append(el("li", "muted", "No one to message yet."));
    }
    async openThread(contact, scroll = true) {
      this.contact = contact;
      const data = await this.call("GET", `/messages/with/${encodeURIComponent(contact.id)}`);
      if (this.contact?.id !== contact.id) return;
      this.contacts.hidden = true; this.thread.hidden = false;
      this.threadTitle.textContent = data.contact.full_name;
      this.messages.replaceChildren();
      for (const m of data.messages) {
        const item = el("li", m.mine ? "message-mine" : "message-theirs");
        item.append(el("p", "", m.body), el("small", "", time(m.created_at) + (m.mine ? (m.read ? " · read" : " · sent") : "")));
        this.messages.append(item);
      }
      if (!data.messages.length) this.messages.append(el("li", "muted", "No messages yet."));
      if (scroll) this.messages.scrollTop = this.messages.scrollHeight;
    }
    clear() { clearTimeout(this.timer); this.version++; this.contact = null; this.contacts.replaceChildren(); this.messages.replaceChildren(); this.thread.hidden = true; this.contacts.hidden = false; this.title.textContent = "Messages"; }
  }

  window.FeedMessages = { RaceFeed, Messages };
})();
