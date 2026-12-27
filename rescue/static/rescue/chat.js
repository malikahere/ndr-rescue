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
  showOptions(data.options);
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

// Day and time buttons under the question. A tap on a day, then on a time, sends a normal message.
let options = null;
let chosen = "";
const choices = node("div", "bubble left options");
choices.setAttribute("role", "group");

function showOptions(fresh) {
  const changed = JSON.stringify(fresh) !== JSON.stringify(options);
  options = fresh;
  if (!options) return choices.remove();
  if (changed) {
    chosen = options.days.some((day) => day.date === options.chosen) ? options.chosen : "";
    drawOptions();
  }
  if (thread.lastElementChild === choices) return;
  thread.append(choices); // always right below the newest message
  thread.scrollTop = thread.scrollHeight;
}

function option(label, on, tap) {
  const button = node("button", on ? "" : "plain", label);
  button.type = "button";
  button.addEventListener("click", tap);
  return button;
}

function drawOptions() {
  const days = node("div", "row");
  for (const day of options.days) {
    const button = option(day.label, day.date === chosen, () => {
      chosen = day.date;
      drawOptions();
      thread.scrollTop = thread.scrollHeight;
      choices.querySelector(".times button").focus();
    });
    button.setAttribute("aria-pressed", day.date === chosen);
    days.append(button);
  }
  choices.setAttribute("aria-label", options.title);
  choices.replaceChildren(node("b", "", options.title), days);
  const day = options.days.find((d) => d.date === chosen);
  if (!day) return;
  const times = node("div", "row times");
  times.append(...day.times.map((time) => option(time.label, false, () => say(time.send, false))));
  choices.append(times);
}

async function refresh() {
  if (busy) return;
  try {
    const response = await fetch(`${box.dataset.url}?after=${last}`);
    const data = response.ok && await response.json();
    if (data && !busy) show(data); // a message is on its way: its own answer is newer
  } catch { /* offline: the next poll tries again */ }
}

// Read at send time: logging in to the console in another tab changes the token.
const token = () => document.cookie.match(/(?:^|; )csrftoken=([^;]+)/)?.[1] || box.dataset.csrf;

function post(url, fields = {}) {
  return fetch(url, { method: "POST", body: new URLSearchParams({ csrfmiddlewaretoken: token(), ...fields }) });
}

function notice(text) {
  document.getElementById("notice")?.remove();
  const element = node("div", "bubble left muted", text);
  element.id = "notice";
  thread.append(element);
  thread.scrollTop = thread.scrollHeight;
}

async function say(text, focus = true) {
  if (!text.trim() || busy) return;
  busy = true;
  form.querySelector("button").disabled = true;
  const typing = node("div", "bubble left muted", "typing…");
  try {
    const sending = post(`${box.dataset.url}?after=${last}`, { text });
    input.value = "";
    choices.remove();
    thread.append(typing);
    thread.scrollTop = thread.scrollHeight;
    const response = await sending;
    typing.remove();
    if (!response.ok) throw new Error(response.status);
    document.getElementById("notice")?.remove();
    show(await response.json());
  } catch (problem) {
    typing.remove();
    const out = problem.message === "403";
    if (out) input.value = text;
    // The text is stored before it is answered, so look before asking the customer to send it again.
    busy = false;
    await refresh();
    const arrived = [...thread.querySelectorAll(".bubble.customer")].at(-1)?.firstChild.textContent === text;
    if (!arrived) input.value = text;
    notice(out ? "This page is out of date. Please reload it and send again." : arrived ? "This is taking longer than usual. The answer will appear here." : "Could not send. Please try again.");
  }
  busy = false;
  form.querySelector("button").disabled = false;
  if (focus) input.focus(); // after a tap on an option, a phone keyboard would only be in the way
}

form.addEventListener("submit", (event) => { event.preventDefault(); say(input.value); });
document.querySelectorAll("[data-say]").forEach((button) => button.addEventListener("click", () => say(button.dataset.say)));
document.getElementById("skip")?.addEventListener("click", async (event) => {
  event.target.disabled = true;
  try {
    const response = await post(event.target.dataset.url);
    await refresh();
    notice(response.ok ? (await response.json()).result : "That did not work. Please try again.");
  } catch { notice("That did not work. Please try again."); }
  event.target.disabled = false;
});
refresh();
setInterval(refresh, 3000);
