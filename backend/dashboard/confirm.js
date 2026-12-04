/* In-page confirmations instead of the browser's confirm() and prompt() boxes, which look
   different on every phone and can be blocked. ConfirmDialog.ask() resolves to {reason} when the
   person confirms, or null when they cancel (Cancel, Escape or the close button). */
(function () {
  "use strict";
  let dialog, title, text, reasonLabel, reason, error, confirm, cancel, resolver = null, needsReason = false;

  function el(tag, className, content) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (content !== undefined) node.textContent = content;
    return node;
  }

  function build() {
    dialog = el("dialog", "app-confirm");
    dialog.setAttribute("aria-labelledby", "app-confirm-title");
    dialog.setAttribute("aria-describedby", "app-confirm-text");
    const form = el("form");
    title = el("h2"); title.id = "app-confirm-title";
    text = el("p", "app-confirm-text"); text.id = "app-confirm-text";
    reasonLabel = el("label", "app-confirm-reason");
    const labelText = el("span");
    reason = el("textarea"); reason.rows = 3; reason.maxLength = 300;
    reasonLabel.append(labelText, reason);
    error = el("p", "app-confirm-error"); error.setAttribute("role", "alert");
    const actions = el("div", "app-confirm-actions");
    cancel = el("button", "outline", "Cancel"); cancel.type = "button";
    confirm = el("button", "primary", "Confirm"); confirm.type = "submit";
    actions.append(cancel, confirm);
    form.append(title, text, reasonLabel, error, actions);
    dialog.append(form);
    document.body.append(dialog);
    cancel.addEventListener("click", () => finish(null));
    dialog.addEventListener("cancel", (event) => { event.preventDefault(); finish(null); });
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const value = reason.value.trim();
      if (needsReason && !value) { error.textContent = "Please enter a reason."; reason.focus(); return; }
      finish({ reason: value });
    });
  }

  function finish(result) {
    if (!resolver) return;
    const done = resolver; resolver = null;
    if (dialog.open) dialog.close();
    done(result);
  }

  function ask({ title: heading, message, confirmLabel = "Confirm", cancelLabel = "Cancel", danger = false, reasonPrompt = null } = {}) {
    if (!dialog) build();
    if (resolver) finish(null);
    title.textContent = heading || "Are you sure?";
    text.textContent = message || "";
    text.hidden = !message;
    needsReason = Boolean(reasonPrompt);
    reasonLabel.hidden = !needsReason;
    reasonLabel.firstChild.textContent = reasonPrompt || "";
    reason.value = ""; error.textContent = "";
    confirm.textContent = confirmLabel; cancel.textContent = cancelLabel;
    confirm.classList.toggle("danger", Boolean(danger));
    return new Promise((resolve) => {
      resolver = resolve;
      dialog.showModal();
      (needsReason ? reason : cancel).focus();
    });
  }

  window.ConfirmDialog = { ask };
})();
