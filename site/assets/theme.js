// Runs before first paint so the saved theme applies without a flash.
(function () {
  var saved = null;
  try { saved = localStorage.getItem("shelflib-theme"); } catch (e) { /* storage blocked: follow the system */ }
  if (saved === "light" || saved === "dark") document.documentElement.dataset.theme = saved;
})();
