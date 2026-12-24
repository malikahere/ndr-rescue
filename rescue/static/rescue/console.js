// Re-fetch one part of the page every few seconds, unless the user is typing in it.
const live = document.getElementById("live");
if (live) {
  const bottom = () => { const t = live.querySelector(".thread"); if (t) t.scrollTop = t.scrollHeight; };
  bottom();
  setInterval(async () => {
    if (document.hidden || live.contains(document.activeElement)) return;
    const url = new URL(location.href);
    url.searchParams.set("partial", "1");
    try {
      const response = await fetch(url);
      if (!response.ok || response.redirected) return;
      const html = await response.text();
      if (html !== live.dataset.last) { live.innerHTML = html; live.dataset.last = html; bottom(); }
    } catch { /* keep the old view */ }
  }, 4000);
}
document.querySelectorAll("form.filters select, form.filters input[type=checkbox]").forEach((field) =>
  field.addEventListener("change", () => field.form.requestSubmit()));
document.querySelectorAll("form[data-confirm]").forEach((form) =>
  form.addEventListener("submit", (event) => { if (!confirm(form.dataset.confirm)) event.preventDefault(); }));
// One click, one write.
document.querySelectorAll("form[method=post]").forEach((form) =>
  form.addEventListener("submit", () => setTimeout(() => form.querySelectorAll("button").forEach((b) => (b.disabled = true)))));
