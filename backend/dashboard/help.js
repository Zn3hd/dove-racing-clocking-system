"use strict";
/* Help page: fills in the version and the release notes from the public API. */
(async () => {
  const el = (tag, text) => { const node = document.createElement(tag); if (text !== undefined) node.textContent = text; return node; };
  const notes = document.getElementById("release-notes");
  try {
    const response = await fetch("/whats-new", { cache: "no-store", credentials: "omit" });
    if (!response.ok) throw new Error();
    const data = await response.json();
    document.querySelectorAll(".app-version").forEach((node) => { node.textContent = data.version; });
    notes.replaceChildren();
    for (const release of data.releases) {
      const block = el("details");
      if (!notes.children.length) block.open = true;
      block.append(el("summary", release.title));
      for (const section of release.sections) {
        block.append(el("h3", section.title));
        const list = el("ul");
        for (const item of section.items) list.append(el("li", item));
        block.append(list);
      }
      notes.append(block);
    }
    if (!data.releases.length) notes.replaceChildren(el("p", "Release notes are not available on this server."));
  } catch {
    notes.replaceChildren(el("p", "Release notes could not be loaded."));
  }
})();
