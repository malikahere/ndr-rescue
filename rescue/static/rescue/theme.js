// Light or dark. Loaded in <head> without defer, so a dark page never flashes white first.
(() => {
  const root = document.documentElement;
  const show = (theme) => { root.dataset.theme = theme === "dark" ? "dark" : "light"; };
  let saved = null;
  try { saved = localStorage.getItem("theme"); } catch { /* storage blocked: start light */ }
  show(saved);
  document.addEventListener("click", (event) => {
    if (!event.target.closest("button.theme")) return;
    show(root.dataset.theme === "dark" ? "light" : "dark");
    try { localStorage.setItem("theme", root.dataset.theme); } catch { /* lasts for this page only */ }
  });
  addEventListener("storage", (event) => { if (event.key === "theme") show(event.newValue); }); // other open tabs follow
})();
