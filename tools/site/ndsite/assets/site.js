// Theme: follow the system unless the reader chose light or dark (kept in localStorage).
(function () {
  "use strict";
  var root = document.documentElement;
  var order = ["auto", "light", "dark"];
  var labels = { auto: "Auto", light: "Light", dark: "Dark" };
  function current() {
    var t = root.getAttribute("data-theme");
    return t === "light" || t === "dark" ? t : "auto";
  }
  function show(button) {
    var t = current();
    button.querySelector(".theme-label").textContent = labels[t];
    button.setAttribute("aria-label", "Colour theme: " + labels[t] + ". Change");
  }
  var button = document.querySelector(".theme-toggle");
  if (!button) return;
  show(button);
  button.addEventListener("click", function () {
    var next = order[(order.indexOf(current()) + 1) % order.length];
    if (next === "auto") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", next);
    try {
      if (next === "auto") localStorage.removeItem("nd-theme");
      else localStorage.setItem("nd-theme", next);
    } catch (_) { /* storage blocked: the choice lasts for this page */ }
    show(button);
  });
})();
