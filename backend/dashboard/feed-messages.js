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

  const SVG_NS = "http://www.w3.org/2000/svg";
  function svgIcon(paths, { fill = "none", stroke = "currentColor", size = 18 } = {}) {
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("width", size); svg.setAttribute("height", size);
    svg.setAttribute("aria-hidden", "true"); svg.setAttribute("fill", fill); svg.setAttribute("stroke", stroke);
    svg.setAttribute("stroke-width", "2"); svg.setAttribute("stroke-linecap", "round"); svg.setAttribute("stroke-linejoin", "round");
    for (const d of paths) { const path = document.createElementNS(SVG_NS, "path"); path.setAttribute("d", d); svg.append(path); }
    return svg;
  }
  const ICONS = {
    heart: ["M12 21 4.5 13.5a5 5 0 0 1 7.5-6.6 5 5 0 0 1 7.5 6.6z"],
    comment: ["M21 11.5a8.4 8.4 0 0 1-9 8.4 8.6 8.6 0 0 1-3.8-.9L3 21l1.9-5.1A8.4 8.4 0 1 1 21 11.5z"],
    photo: ["M3 7a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z", "M9 11a2 2 0 1 0 0-.01", "M21 17l-5-5-7 7"],
    pin: ["M12 21s-7-6.2-7-11.5A7 7 0 0 1 19 9.5C19 14.8 12 21 12 21z", "M12 12a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z"],
    weather: ["M3 12h4l3-8 4 16 3-8h4"],
    flag: ["M4 21V4", "M4 4h12l-2 4 2 4H4"],
    clock: ["M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z", "M12 7v5l3 2"],
    open: ["M9 11l3 3 8-8", "M20 12v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h9"],
    stop: ["M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z", "M9 9h6v6H9z"],
    trophy: ["M8 21h8", "M12 17v4", "M7 4h10v5a5 5 0 0 1-10 0z", "M17 6h3v2a3 3 0 0 1-3 3", "M7 6H4v2a3 3 0 0 0 3 3"],
    more: ["M5 12h.01", "M12 12h.01", "M19 12h.01"],
    send: ["M22 2 11 13", "M22 2 15 22l-4-9-9-4 20-7z"],
    close: ["M18 6 6 18", "M6 6l12 12"],
  };
  const NOTICE = {
    opened: { icon: "open", tone: "blue", title: "Registration open" },
    started: { icon: "flag", tone: "green", title: "Race started" },
    rescheduled: { icon: "clock", tone: "amber", title: "Schedule changed" },
    closed: { icon: "stop", tone: "slate", title: "Clocking closed" },
  };
  const TAGS = { checkin: { icon: "pin", label: "Loft check-in" }, weather: { icon: "weather", label: "Weather" } };
  const AVATAR_TONES = ["blue", "green", "amber", "rose", "teal", "violet"];
  function toneFor(name) { let h = 0; for (const c of String(name || "")) h = (h * 31 + c.charCodeAt(0)) >>> 0; return AVATAR_TONES[h % AVATAR_TONES.length]; }
  function ago(value) {
    const seconds = Math.max(0, (Date.now() - new Date(value).getTime()) / 1000);
    if (seconds < 60) return "now";
    if (seconds < 3600) return Math.floor(seconds / 60) + " min";
    if (seconds < 86400) return Math.floor(seconds / 3600) + "h";
    return new Date(value).toLocaleDateString("en-PH", { timeZone: "Asia/Manila", month: "short", day: "numeric" });
  }
  const initialsOf = (name) => String(name || "?").trim().split(/\s+/).slice(0, 2).map((w) => w[0]).join("").toUpperCase();

  /* Social race feed: composer, posts with likes, comments and photos, and race notices. */
  class RaceFeed {
    constructor(root, call, raw) {
      this.root = root; this.call = call; this.raw = raw; this.raceId = ""; this.timer = null; this.version = 0;
      this.signature = ""; this.drafts = new Map(); this.openReplies = new Set(); this.expanded = new Map();
      this.blobs = new Map(); this.tag = null; this.photo = null;
      root.classList.add("feed-panel");
      this.composer = this.buildComposer();
      this.list = el("div", "feed-list"); this.list.setAttribute("aria-live", "polite");
      this.status = el("p", "feed-status"); this.status.setAttribute("role", "status");
      root.append(this.composer, this.status, this.list);
      root.hidden = true;
    }

    buildComposer() {
      const card = el("form", "feed-card feed-composer");
      card.setAttribute("aria-label", "Write a post");
      const row = el("div", "feed-composer-row");
      this.box = el("textarea"); this.box.rows = 1; this.box.maxLength = 1000;
      this.box.placeholder = "Share an update with the club…"; this.box.setAttribute("aria-label", "Write a post");
      this.box.addEventListener("input", () => { this.box.style.height = "auto"; this.box.style.height = Math.min(this.box.scrollHeight, 160) + "px"; });
      row.append(el("span", "feed-avatar feed-avatar-me tone-blue", "You"), this.box);
      this.chips = el("div", "feed-chips");
      this.preview = el("div", "feed-photo-preview"); this.preview.hidden = true;
      const actions = el("div", "feed-composer-actions");
      const fileInput = el("input"); fileInput.type = "file"; fileInput.accept = "image/jpeg,image/png,image/webp"; fileInput.className = "feed-visually-hidden";
      const photo = el("label", "feed-action tone-green"); photo.append(svgIcon(ICONS.photo), document.createTextNode("Photo"), fileInput);
      const checkin = el("button", "feed-action tone-blue"); checkin.type = "button"; checkin.append(svgIcon(ICONS.pin), document.createTextNode("Check-in"));
      const weather = el("button", "feed-action tone-amber"); weather.type = "button"; weather.append(svgIcon(ICONS.weather), document.createTextNode("Weather"));
      this.postButton = el("button", "feed-post-button", "Post"); this.postButton.type = "submit";
      actions.append(photo, checkin, weather, this.postButton);
      card.append(row, this.chips, this.preview, actions);
      fileInput.addEventListener("change", () => { const file = fileInput.files[0]; fileInput.value = ""; if (file) this.setPhoto(file); });
      checkin.addEventListener("click", () => this.setTag(this.tag === "checkin" ? null : "checkin"));
      weather.addEventListener("click", () => this.setTag(this.tag === "weather" ? null : "weather"));
      card.addEventListener("submit", (event) => { event.preventDefault(); this.submit(); });
      return card;
    }

    setTag(tag) {
      this.tag = tag;
      this.chips.replaceChildren();
      if (tag) {
        const chip = el("span", "feed-chip"); chip.append(svgIcon(ICONS[TAGS[tag].icon], { size: 14 }), document.createTextNode(TAGS[tag].label));
        const remove = el("button", "feed-chip-remove"); remove.type = "button"; remove.setAttribute("aria-label", "Remove " + TAGS[tag].label);
        remove.append(svgIcon(ICONS.close, { size: 12 })); remove.addEventListener("click", () => this.setTag(null));
        chip.append(remove); this.chips.append(chip);
      }
      this.box.placeholder = tag === "checkin" ? "Add a note to your check-in (optional)…" : tag === "weather" ? "How is the weather at your loft?" : "Share an update with the club…";
    }

    setPhoto(file) {
      this.photo = file;
      if (this.previewUrl) URL.revokeObjectURL(this.previewUrl);
      this.previewUrl = URL.createObjectURL(file);
      const img = el("img"); img.src = this.previewUrl; img.alt = "Photo to post";
      const remove = el("button", "feed-photo-remove"); remove.type = "button"; remove.setAttribute("aria-label", "Remove photo");
      remove.append(svgIcon(ICONS.close, { size: 14 }));
      remove.addEventListener("click", () => { this.photo = null; this.preview.hidden = true; this.preview.replaceChildren(); });
      this.preview.replaceChildren(img, remove); this.preview.hidden = false;
    }

    async submit() {
      const body = this.box.value.trim();
      if (!body && this.tag !== "checkin") { this.status.textContent = "Write something first."; return; }
      this.postButton.disabled = true; this.status.textContent = "";
      try {
        const created = await this.call("POST", `/races/${encodeURIComponent(this.raceId)}/feed`, { body, tag: this.tag });
        if (this.photo) await this.raw(`/races/${encodeURIComponent(this.raceId)}/feed/${encodeURIComponent(created.id)}/photo`,
          { method: "PUT", headers: { "Content-Type": this.photo.type }, body: this.photo });
        this.box.value = ""; this.box.style.height = "auto"; this.setTag(null);
        this.photo = null; this.preview.hidden = true; this.preview.replaceChildren();
        await this.load();
      } catch (error) { this.status.textContent = error.message; }
      finally { this.postButton.disabled = false; }
    }

    show(raceId) {
      if (!raceId) { this.clear(); return; }
      if (raceId === this.raceId) return;
      this.raceId = raceId; this.signature = ""; this.list.replaceChildren(); this.root.hidden = false;
      this.load();
    }

    async load() {
      const version = ++this.version, race = this.raceId;
      clearTimeout(this.timer);
      try {
        const data = await this.call("GET", `/races/${encodeURIComponent(race)}/feed`);
        if (version !== this.version || race !== this.raceId) return;
        const signature = JSON.stringify(data.posts.map((p) => [p.id, p.hidden, p.like_count, p.liked, p.reply_count, p.has_photo]));
        if (signature !== this.signature) { this.signature = signature; this.data = data; this.render(); }
        this.status.textContent = "";
      } catch (error) { if (error.name !== "AbortError" && version === this.version) this.status.textContent = "Feed unavailable: " + error.message; }
      finally { if (race === this.raceId && this.raceId) this.timer = setTimeout(() => this.load(), FEED_REFRESH_MS); }
    }

    /* Photos and loft avatars need the session, so they are fetched and shown as blob: URLs. */
    image(path, holder, alt, fallback) {
      const cached = this.blobs.get(path);
      const put = (url) => { if (!url) { if (fallback) fallback(); return; } const img = el("img"); img.src = url; img.alt = alt; holder.replaceChildren(img); };
      if (cached !== undefined) { cached.then ? cached.then(put) : put(cached); return; }
      const pending = this.raw(path).then((r) => r.blob()).then((b) => URL.createObjectURL(b)).catch(() => null);
      this.blobs.set(path, pending);
      pending.then((url) => { this.blobs.set(path, url); put(url); });
    }

    avatar(author, size = "") {
      const node = el("span", `feed-avatar ${size} tone-${toneFor(author?.name)}`, initialsOf(author?.name));
      if (author?.loft_has_photo && author.loft_id) this.image(`/lofts/${encodeURIComponent(author.loft_id)}/photo`, node, "", null);
      return node;
    }

    render() {
      this.list.replaceChildren();
      for (const post of this.data.posts) this.list.append(post.kind === "system" ? this.notice(post) : this.postCard(post));
      if (!this.data.posts.length) this.list.append(el("p", "feed-empty", "No posts yet. Be the first to say hello to the club."));
    }

    notice(post) {
      if (post.topic === "winner") {
        const card = el("article", "feed-card feed-winner");
        const label = el("div", "feed-winner-label"); label.append(svgIcon(ICONS.trophy, { size: 16 }), document.createTextNode("RACE RESULT · PROVISIONAL"));
        card.append(label, el("p", "feed-winner-body", post.body.replace(/^Winner:\s*/, "")), el("small", "feed-meta", ago(post.created_at)));
        card.append(this.reactions(post, false));
        return card;
      }
      const meta = NOTICE[post.topic] || { icon: "flag", tone: "slate", title: "Race update" };
      const card = el("article", `feed-card feed-notice tone-${meta.tone}`);
      const icon = el("span", "feed-notice-icon"); icon.append(svgIcon(ICONS[meta.icon], { size: 20 }));
      const text = el("div", "feed-notice-text"); text.append(el("strong", "", meta.title), el("span", "", post.body));
      card.append(icon, text, el("small", "feed-meta", ago(post.created_at)));
      return card;
    }

    postCard(post) {
      const card = el("article", "feed-card feed-post" + (post.hidden ? " feed-hidden" : ""));
      const header = el("header", "feed-post-header");
      const who = el("div", "feed-who");
      const line = el("div", "feed-name-line");
      line.append(el("strong", "", post.author?.name || "Former member"));
      if (post.author?.role) line.append(el("span", `feed-role role-${post.author.role}`, ROLE[post.author.role] || post.author.role));
      who.append(line, el("small", "feed-meta", [post.author?.loft_name, ago(post.created_at)].filter(Boolean).join(" · ")));
      header.append(this.avatar(post.author), who);
      if (this.data.can_moderate && !post.hidden) {
        const more = el("button", "feed-icon-button"); more.type = "button"; more.setAttribute("aria-label", "Hide this post");
        more.title = "Hide this post"; more.append(svgIcon(ICONS.more, { size: 20, stroke: "#5d6a82" }));
        more.addEventListener("click", () => this.hide(post));
        header.append(more);
      }
      card.append(header);
      if (post.tag && TAGS[post.tag]) {
        const tag = el("span", `feed-tag tag-${post.tag}`); tag.append(svgIcon(ICONS[TAGS[post.tag].icon], { size: 14 }), document.createTextNode(TAGS[post.tag].label));
        card.append(tag);
      }
      card.append(el("p", "feed-body", post.body));
      if (post.has_photo) {
        const photo = el("div", "feed-photo"); photo.append(el("span", "feed-photo-loading", "Loading photo…"));
        this.image(`/races/${encodeURIComponent(this.raceId)}/feed/${encodeURIComponent(post.id)}/photo`, photo, "Photo shared by " + (post.author?.name || "a member"), () => photo.remove());
        card.append(photo);
      }
      if (post.hidden) card.append(el("small", "feed-meta", "Hidden from members and guests" + (post.hidden_reason ? ": " + post.hidden_reason : "")));
      card.append(this.reactions(post, true));
      if (post.reply_count || this.openReplies.has(post.id)) card.append(this.replies(post));
      return card;
    }

    reactions(post, withComments) {
      const wrap = el("div", "feed-reactions");
      const counts = el("div", "feed-counts");
      const likes = el("span", "feed-like-count");
      if (post.like_count) { const dot = el("span", "feed-heart-dot"); dot.append(svgIcon(ICONS.heart, { size: 11, fill: "#fff", stroke: "none" })); likes.append(dot, document.createTextNode(String(post.like_count))); }
      counts.append(likes);
      if (withComments && post.reply_count) counts.append(el("span", "", `${post.reply_count} comment${post.reply_count === 1 ? "" : "s"}`));
      const actions = el("div", "feed-buttons");
      const like = el("button", "feed-button" + (post.liked ? " is-liked" : "")); like.type = "button";
      like.setAttribute("aria-pressed", String(post.liked));
      like.append(svgIcon(ICONS.heart, post.liked ? { fill: "currentColor" } : {}), document.createTextNode(post.liked ? "Liked" : "Like"));
      like.addEventListener("click", () => this.toggleLike(post, like));
      actions.append(like);
      if (withComments) {
        const comment = el("button", "feed-button"); comment.type = "button";
        comment.append(svgIcon(ICONS.comment), document.createTextNode("Comment"));
        comment.addEventListener("click", () => { this.openReplies.add(post.id); this.render(); this.list.querySelector(`[data-reply-for="${post.id}"]`)?.focus(); });
        actions.append(comment);
      }
      if (post.like_count || (withComments && post.reply_count)) wrap.append(counts);
      wrap.append(actions);
      return wrap;
    }

    replies(post) {
      const box = el("div", "feed-replies");
      const all = this.expanded.get(post.id);
      const shown = all || post.replies;
      if (!all && post.reply_count > post.replies.length) {
        const more = el("button", "feed-link", `View all ${post.reply_count} comments`); more.type = "button";
        more.addEventListener("click", async () => {
          try { const data = await this.call("GET", `/races/${encodeURIComponent(this.raceId)}/feed/${encodeURIComponent(post.id)}/replies`); this.expanded.set(post.id, data.replies); this.render(); }
          catch (error) { this.status.textContent = error.message; }
        });
        box.append(more);
      }
      for (const reply of shown) {
        const row = el("div", "feed-reply" + (reply.hidden ? " feed-hidden" : ""));
        const bubble = el("div", "feed-reply-bubble");
        const name = el("strong", "", reply.author?.name || "Former member");
        if (reply.author?.role) name.append(el("span", `feed-role-inline role-${reply.author.role}`, " · " + (ROLE[reply.author.role] || reply.author.role)));
        bubble.append(name, el("span", "", reply.body));
        const meta = el("div", "feed-reply-meta"); meta.append(el("small", "", ago(reply.created_at)));
        if (this.data.can_moderate && !reply.hidden) {
          const hide = el("button", "feed-link", "Hide"); hide.type = "button"; hide.addEventListener("click", () => this.hide(reply)); meta.append(hide);
        }
        const col = el("div", "feed-reply-col"); col.append(bubble, meta);
        row.append(this.avatar(reply.author, "feed-avatar-small"), col);
        box.append(row);
      }
      const form = el("form", "feed-reply-form");
      const input = el("input"); input.placeholder = "Write a comment…"; input.maxLength = 1000; input.dataset.replyFor = post.id;
      input.setAttribute("aria-label", "Write a comment"); input.value = this.drafts.get(post.id) || "";
      input.addEventListener("input", () => this.drafts.set(post.id, input.value));
      const send = el("button", "feed-reply-send"); send.type = "submit"; send.setAttribute("aria-label", "Send comment"); send.append(svgIcon(ICONS.send, { size: 16 }));
      form.append(input, send);
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        const body = input.value.trim(); if (!body) return;
        send.disabled = true;
        try {
          await this.call("POST", `/races/${encodeURIComponent(this.raceId)}/feed`, { body, parent_id: post.id });
          this.drafts.delete(post.id); this.openReplies.add(post.id); this.expanded.delete(post.id); this.signature = "";
          await this.load();
        } catch (error) { this.status.textContent = error.message; send.disabled = false; }
      });
      box.append(form);
      return box;
    }

    async toggleLike(post, button) {
      button.disabled = true;
      try {
        const result = await this.call("POST", `/races/${encodeURIComponent(this.raceId)}/feed/${encodeURIComponent(post.id)}/like`, {});
        post.liked = result.liked; post.like_count = result.like_count; this.signature = ""; this.render();
      } catch (error) { this.status.textContent = error.message; button.disabled = false; }
    }

    async hide(post) {
      const answer = await window.ConfirmDialog.ask({ title: "Hide this post?", message: "Members will no longer see it. Officials still can, with your reason.",
        confirmLabel: "Hide post", danger: true, reasonPrompt: "Reason (shown to officials)" });
      if (!answer) return;
      const reason = answer.reason;
      try { await this.call("POST", `/races/${encodeURIComponent(this.raceId)}/feed/${encodeURIComponent(post.id)}/hide`, { reason }); this.signature = ""; this.expanded.delete(post.parent_id); await this.load(); }
      catch (error) { this.status.textContent = error.message; }
    }

    clear() {
      clearTimeout(this.timer); this.version++; this.raceId = ""; this.signature = ""; this.list.replaceChildren(); this.root.hidden = true;
      this.drafts.clear(); this.openReplies.clear(); this.expanded.clear();
      for (const url of this.blobs.values()) if (typeof url === "string") URL.revokeObjectURL(url);
      this.blobs.clear();
    }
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
