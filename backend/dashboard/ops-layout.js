"use strict";
/* Race operations in two groups, race-day work first, with a section bar that stays in view and
   shows where you are. Every card stays on the page (nothing is hidden behind tabs), so officials
   can still scroll through it all on race day. Runs after operations, rings-admin and readers. */
(() => {
  const host = document.getElementById("operations-view");
  const nav = host?.querySelector(".operations-nav");
  if (!host || !nav) return;
  const groups = [
    ["Race day", "Start the selected race, review arrivals and issue QR clocking labels.",
      [["ops-registration", "Race"], ["ops-evidence", "Review arrivals"], ["ops-qr-panel", "QR labels"]]],
    ["Setup", "Before the season and between races: rings, pigeons, new races and loft readers.",
      [["rings-panel", "Rings & registrations"], ["ops-pigeon-panel", "Pigeons"], ["ops-race-panel", "New race"],
       ["reader-setup", "Readers"], ["ops-simulator-panel", "Test tools"]]],
  ];
  nav.replaceChildren();
  nav.classList.add("ops-sections-nav");
  nav.setAttribute("aria-label", "Race operations sections");
  let after = nav;
  const links = new Map();
  for (const [name, help, cards] of groups) {
    const group = document.createElement("section");
    group.className = "ops-group";
    group.setAttribute("aria-label", name);
    const heading = document.createElement("div");
    heading.className = "ops-group-heading";
    const title = document.createElement("h2"); title.textContent = name;
    const text = document.createElement("p"); text.className = "muted"; text.textContent = help;
    heading.append(title, text);
    group.append(heading);
    const label = document.createElement("span");
    label.className = "ops-nav-group"; label.textContent = name;
    nav.append(label);
    for (const [id, linkText] of cards) {
      const card = document.getElementById(id);
      if (!card) continue;
      group.append(card);
      const link = document.createElement("a");
      link.href = "#" + id; link.textContent = linkText;
      nav.append(link); links.set(card, link);
    }
    after.after(group); after = group;
  }
  for (const grid of host.querySelectorAll(".operations-grid")) if (!grid.children.length) grid.remove();

  // Highlight the card being read: the last one whose top has passed under the section bar.
  let pending = false;
  function highlight() {
    pending = false;
    if (host.hidden) return;
    const line = nav.getBoundingClientRect().bottom + 24;
    let current = null;
    for (const card of links.keys()) if (card.getBoundingClientRect().top <= line) current = card;
    for (const [card, link] of links) link.toggleAttribute("aria-current", card === current);
  }
  window.addEventListener("scroll", () => { if (!pending) { pending = true; requestAnimationFrame(highlight); } }, { passive: true });
  highlight();
})();
