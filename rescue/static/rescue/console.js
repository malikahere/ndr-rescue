// Re-fetch one part of the page every few seconds, unless the user is typing in it.
const live = document.getElementById("live");
if (live) {
  const thread = () => live.querySelector(".thread");
  const state = () => live.querySelector("#state")?.dataset.state;
  const first = state();
  if (thread()) thread().scrollTop = thread().scrollHeight;
  const typing = () => document.activeElement?.matches("input:not([type=checkbox]), textarea") || document.querySelector("details[open]");
  setInterval(async () => {
    if (document.hidden || live.contains(document.activeElement)) return;
    const url = new URL(location.href);
    url.searchParams.set("partial", "1");
    try {
      const response = await fetch(url);
      if (!response.ok || response.redirected) return;
      const html = await response.text();
      if (html === live.dataset.last) return;
      const old = thread();
      const atEnd = !old || old.scrollHeight - old.scrollTop - old.clientHeight < 40;
      const top = old?.scrollTop;
      live.innerHTML = html;
      live.dataset.last = html;
      if (thread()) thread().scrollTop = atEnd ? thread().scrollHeight : top; // do not pull a reader back down
      if (state() === first) return;
      // Someone else took it, or the customer opted out: the buttons above are out of date.
      if (typing()) document.getElementById("changed").hidden = false;
      else location.reload();
    } catch { /* keep the old view */ }
  }, 4000);
}
document.querySelectorAll("form.filters select, form.filters input[type=checkbox]").forEach((field) => {
  if (field.form.method === "get") field.addEventListener("change", () => field.form.requestSubmit());
});
// One click, one write. A cancelled confirmation sends nothing and leaves the button usable.
document.querySelectorAll("form[method=post]").forEach((form) =>
  form.addEventListener("submit", (event) => {
    if (form.dataset.confirm && !confirm(form.dataset.confirm)) return event.preventDefault();
    setTimeout(() => form.querySelectorAll("button").forEach((b) => (b.disabled = true)));
  }));
// Coming back with the browser's Back button shows the page as we left it, with dead buttons.
addEventListener("pageshow", (event) => {
  if (event.persisted) document.querySelectorAll("button:disabled").forEach((b) => (b.disabled = false));
});
