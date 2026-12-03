/* Plain-language messages for failed requests. A server message (detail) wins when there is one;
   these cover the cases where only an HTTP status is known. */
(function (root) {
  "use strict";
  function forStatus(status) {
    if (status === 400 || status === 422) return "Some details are missing or not valid. Check the form and try again.";
    if (status === 401) return "Your session has ended. Please sign in again.";
    if (status === 403) return "You don't have permission to do that.";
    if (status === 404) return "That item could not be found. It may have been removed.";
    if (status === 409) return "That conflicts with a recent change. Refresh and try again.";
    if (status === 413) return "That file is too large.";
    if (status === 429) return "Too many attempts. Please wait a minute and try again.";
    if (status >= 500) return "The server had a problem. Please try again in a moment.";
    return "Something went wrong. Please try again.";
  }
  const HumanError = {
    forStatus,
    offline: "Can't reach the server. Check your internet connection and try again.",
  };
  if (typeof module !== "undefined" && module.exports) module.exports = HumanError;
  else root.HumanError = HumanError;
})(this);
