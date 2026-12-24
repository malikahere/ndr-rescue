// Voice call in the browser: speak the agent's message, listen, send the text to the same agent.
const call = document.getElementById("call");
const state = document.getElementById("state");
const lines = document.getElementById("lines");
const answer = document.getElementById("answer");
const hang = document.getElementById("hang");
const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
let live = false;
let last = 0;
let voice = call.dataset.voice;
let silences = 0;
let listener = null;

function line(text, mine) {
  const bubble = document.createElement("div");
  bubble.className = `bubble ${mine ? "right" : "left"}`;
  bubble.textContent = text;
  lines.append(bubble);
  lines.scrollTop = lines.scrollHeight;
}

function speak(text) {
  return new Promise((resolve) => {
    // Emoji, links and the typed STOP hint make no sense out loud.
    const spoken = text.replace(/https?:\S+/g, "").replace(/\p{Extended_Pictographic}/gu, "").replace(/\(.*?STOP.*?\)/g, "");
    const utterance = new SpeechSynthesisUtterance(spoken);
    utterance.lang = voice;
    utterance.voice = speechSynthesis.getVoices().find((v) => v.lang.replace("_", "-") === voice) || null;
    utterance.onend = utterance.onerror = resolve;
    setTimeout(resolve, 4000 + spoken.length * 120); // some browsers never report the end
    speechSynthesis.speak(utterance);
  });
}

async function talk(messages) {
  state.textContent = "Dellivery is speaking";
  for (const message of messages) {
    last = Math.max(last, message.id);
    if (message.author === "customer" || !live) continue;
    line(message.text, false);
    await speak(message.text);
  }
}

function listen() {
  if (!live) return;
  state.textContent = "Listening, please speak";
  listener = new Recognition();
  listener.lang = voice;
  let heard = "";
  listener.onresult = (event) => { heard = event.results[0][0].transcript; };
  listener.onerror = (event) => { 
    if (event.error === "not-allowed" || event.error === "service-not-allowed") end("Microphone access was refused. Please use the chat.");
    if (event.error === "network" || event.error === "language-not-supported") end("Speech recognition is not available here. Please use Chrome or the chat.");
  };
  listener.onend = async () => {
    if (!live) return;
    if (!heard) {
      silences += 1;
      return silences < 3 ? listen() : end("We could not hear you. Please reply in the chat.");
    }
    silences = 0;
    line(heard, true);
    state.textContent = "One moment";
    try {
      const token = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/)?.[1] || call.dataset.csrf;
      const body = new URLSearchParams({ csrfmiddlewaretoken: token, text: heard });
      const response = await fetch(`${call.dataset.url}?after=${last}`, { method: "POST", body, signal: AbortSignal.timeout(90000) });
      if (!response.ok) throw new Error(response.status);
      const data = await response.json();
      voice = data.voice;
      await talk(data.messages);
      if (data.messages.every((m) => m.author === "customer")) return end("Call ended");
      listen();
    } catch { end("The line dropped. Please use the chat."); }
  };
  listener.start();
}

function end(reason) {
  live = false;
  speechSynthesis.cancel();
  listener?.abort();
  state.textContent = reason;
  answer.disabled = false;
  answer.textContent = "Call again";
  hang.disabled = true;
}

answer.addEventListener("click", async () => {
  if (!Recognition) { state.textContent = "This browser cannot listen. Please use Chrome or Edge, or the chat."; return; }
  live = true;
  silences = 0;
  answer.disabled = true;
  hang.disabled = false;
  try {
    const data = await (await fetch(call.dataset.url, { signal: AbortSignal.timeout(20000) })).json();
    voice = data.voice;
    last = Math.max(0, ...data.messages.map((m) => m.id));
    await talk(data.messages.filter((m) => m.author !== "customer").slice(-1));
    listen();
  } catch { end("Could not connect. Please try again."); }
});
hang.addEventListener("click", () => end("Call ended"));
