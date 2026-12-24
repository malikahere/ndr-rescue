// Customer chat: poll for new messages, send, and keep the demo side panel fresh.
const box = document.getElementById("chat");
const thread = document.getElementById("thread");
const form = document.getElementById("composer");
const input = form.elements.text;
let last = 0;
let busy = false;

function node(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text; // textContent: customer text is never parsed as HTML
  return element;
}

function show(data) {
  for (const message of data.messages) {
    if (message.id <= last) continue;
    last = message.id;
    const mine = message.author === "customer";
    const bubble = node("div", `bubble ${mine ? "right" : "left"} ${message.author}`, message.text);
    bubble.append(node("time", "", message.time));
    thread.append(bubble);
    thread.scrollTop = thread.scrollHeight;
  }
  const panel = document.getElementById("panel");
  if (!panel || !data.panel) return;
  document.getElementById("status").textContent = data.status;
  const facts = document.getElementById("tms");
  facts.replaceChildren(...data.panel.tms.flatMap(([key, value]) => [node("dt", "", key), node("dd", "", value)]));
  document.getElementById("events").replaceChildren(
    ...data.panel.events.map((event) => {
      const row = node("li");
      row.append(node("b", "", event.kind), node("span", "muted small", ` ${event.time}`), node("div", "small", event.detail));
      return row;
    })
  );
}

async function refresh() {
  if (busy) return;
  try {
    const response = await fetch(`${box.dataset.url}?after=${last}`);
    if (response.ok) show(await response.json());
  } catch { /* offline: the next poll tries again */ }
}

async function post(url, fields = {}) {
  const body = new URLSearchParams({ csrfmiddlewaretoken: box.dataset.csrf, ...fields });
  return fetch(url, { method: "POST", body });
}

async function say(text) {
  if (!text.trim() || busy) return;
  busy = true;
  form.querySelector("button").disabled = true;
  const typing = node("div", "bubble left muted", "typing…");
  try {
    const sending = post(`${box.dataset.url}?after=${last}`, { text });
    input.value = "";
    thread.append(typing);
    thread.scrollTop = thread.scrollHeight;
    const response = await sending;
    typing.remove();
    if (!response.ok) throw new Error(response.status);
    show(await response.json());
  } catch {
    typing.remove();
    input.value = text;
    thread.append(node("div", "bubble left muted", "Could not send. Please try again."));
  }
  busy = false;
  form.querySelector("button").disabled = false;
  input.focus();
}

form.addEventListener("submit", (event) => { event.preventDefault(); say(input.value); });
document.querySelectorAll("[data-say]").forEach((button) => button.addEventListener("click", () => say(button.dataset.say)));
document.getElementById("skip")?.addEventListener("click", async (event) => {
  event.target.disabled = true;
  await post(event.target.dataset.url);
  await refresh();
  event.target.disabled = false;
});
refresh();
setInterval(refresh, 3000);
