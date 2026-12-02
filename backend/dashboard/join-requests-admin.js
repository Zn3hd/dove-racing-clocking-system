"use strict";
/* Join requests on the admin Members page: people who signed up and asked to join the club.
   Uses the admin page's api(), post(), element() and message(). Data is set with textContent. */
(() => {
  const view = document.getElementById("members-view");
  const card = element("section", "members-card join-requests");
  card.id = "join-requests";
  card.setAttribute("aria-labelledby", "join-requests-heading");
  card.hidden = true;
  const heading = element("h2", "", "Join requests ");
  heading.id = "join-requests-heading";
  const count = element("span", "count", "0");
  heading.append(count);
  const help = element("p", "muted", "People who signed up and chose this club. Approve to give them access, or decline with a reason they will see when they sign in.");
  const list = element("ul", "join-request-list");
  card.append(heading, help, list);
  view.querySelector(".members-card").before(card);

  let clubId = null, generation = 0;
  const when = (value) => window.PHTime ? PHTime.dateTime(value) : new Date(value).toLocaleString();

  function render(rows) {
    count.textContent = String(rows.length);
    card.hidden = rows.length === 0;
    list.replaceChildren(...rows.map(item));
  }

  function item(row) {
    const li = element("li", "join-request");
    const who = element("div", "join-request-who");
    who.append(element("strong", "", row.full_name), element("span", "muted", [row.email, row.phone].filter(Boolean).join(" · ")));
    const loft = element("p", "join-request-loft", "Loft: " + row.loft_name +
      (row.latitude != null ? ` (${Number(row.latitude).toFixed(5)}, ${Number(row.longitude).toFixed(5)})` : " (no location given)"));
    const meta = element("p", "muted join-request-meta", "Asked " + when(row.created_at));
    li.append(who, loft);
    if (row.message) li.append(element("p", "join-request-message", "“" + row.message + "”"));
    li.append(meta);

    const actions = element("div", "join-request-actions");
    const role = element("select", "");
    role.setAttribute("aria-label", "Approve " + row.full_name + " as");
    role.append(new Option("as member", "member"), new Option("as guest", "guest"));
    const approve = element("button", "primary small", "Approve");
    approve.type = "button";
    const decline = element("button", "outline small", "Decline");
    decline.type = "button";
    actions.append(approve, role, decline);

    const form = element("form", "join-request-decline");
    form.hidden = true;
    const label = element("label", "", "Reason (they will see it)");
    const reason = element("input", "");
    reason.maxLength = 300; reason.required = true;
    label.append(reason);
    const send = element("button", "outline small", "Decline request");
    send.type = "submit";
    form.append(label, send);

    approve.addEventListener("click", async () => {
      approve.disabled = decline.disabled = true;
      try {
        await post(`/clubs/${encodeURIComponent(clubId)}/join-requests/${encodeURIComponent(row.id)}/approve`, { role: role.value });
        message(`${row.full_name} approved as ${role.value}. Verify their loft location before they race.`);
        await load(clubId);
        document.dispatchEvent(new CustomEvent("join-request-approved"));
      } catch (error) {
        approve.disabled = decline.disabled = false;
        if (error.name !== "AbortError") message(error.message, true);
      }
    });
    decline.addEventListener("click", () => { form.hidden = !form.hidden; if (!form.hidden) reason.focus(); });
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      send.disabled = true;
      try {
        await post(`/clubs/${encodeURIComponent(clubId)}/join-requests/${encodeURIComponent(row.id)}/decline`, { reason: reason.value });
        message(`Request from ${row.full_name} declined.`);
        await load(clubId);
      } catch (error) {
        send.disabled = false;
        if (error.name !== "AbortError") message(error.message, true);
      }
    });
    li.append(actions, form);
    return li;
  }

  async function load(id) {
    clubId = id;
    const mine = ++generation;
    if (!id) { render([]); return; }
    try {
      const rows = await api(`/clubs/${encodeURIComponent(id)}/join-requests`);
      if (mine === generation) render(rows);
    } catch (error) {
      if (mine === generation && error.name !== "AbortError") render([]);
    }
  }

  window.JoinRequests = { load, clear() { generation++; clubId = null; render([]); } };
})();
