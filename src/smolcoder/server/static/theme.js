// Runs in <head>, before the page is drawn, so a chosen theme never flashes the other one.
// "system" (the default) leaves data-theme unset and the CSS follows prefers-color-scheme.
(function () {
  const t = localStorage.getItem("theme");
  if (t === "light" || t === "dark") document.documentElement.dataset.theme = t;
})();
