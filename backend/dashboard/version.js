"use strict";
/* Shows the app version wherever an element has class "app-version". */
(async () => {
  try {
    const response = await fetch("/version", { cache: "no-store", credentials: "omit" });
    if (!response.ok) return;
    const { version } = await response.json();
    document.querySelectorAll(".app-version").forEach((node) => { node.textContent = "v" + version; });
  } catch { /* The version label is optional. */ }
})();
