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

// Browsers load their voices late, the online ones last. Wait for the language we need, but not forever.
async function findVoice(lang) {
  for (let tries = 0; ; tries += 1) {
    const voices = speechSynthesis.getVoices();
    const fits = voices.filter((v) => v.lang.replace("_", "-").toLowerCase().startsWith(lang.slice(0, 2)));
    const exact = fits.filter((v) => v.lang.replace("_", "-") === lang);
    const best = (exact.length ? exact : fits).sort((a, b) => /natural|google/i.test(b.name) - /natural|google/i.test(a.name))[0];
    if (best || tries >= 10) return { best, missing: !best && voices.length > 0 }; // an empty list: let the browser try
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
}

function say(sentence, lang, chosen) {
  return new Promise((resolve) => {
    const utterance = new SpeechSynthesisUtterance(sentence);
    utterance.lang = lang;
    if (chosen) utterance.voice = chosen;
    const stuck = setTimeout(() => { speechSynthesis.cancel(); resolve(); }, 5000 + sentence.length * 150); // some browsers never report the end
    utterance.onend = utterance.onerror = () => { clearTimeout(stuck); resolve(); };
    speechSynthesis.speak(utterance);
  });
}

// Every new part starts with a short gap, so use as few as possible. Only Chrome's Google voices need
// parts at all: they go silent after about 15 seconds.
function inParts(text, chosen) {
  const sentences = text.split(/(?<=[.?!।])\s+|\n+/).map((s) => s.trim()).filter((s) => /[\p{L}\p{N}]/u.test(s));
  const limit = /google/i.test(chosen?.name || "") ? 140 : Infinity;
  const parts = [];
  for (const sentence of sentences) {
    const joined = parts.length ? `${parts.at(-1)} ${sentence}` : sentence;
    if (parts.length && joined.length <= limit) parts[parts.length - 1] = joined;
    else parts.push(sentence);
  }
  return parts;
}

async function speak(text, lang) {
  // Emoji, links and the typed STOP hint make no sense out loud.
  const spoken = text.replace(/https?:\S+/g, "").replace(/\p{Extended_Pictographic}/gu, "").replace(/\(.*?STOP.*?\)/g, "");
  const { best, missing } = await findVoice(lang);
  const note = document.getElementById("no-voice");
  note.hidden = !missing;
  if (missing) {
    const name = new Intl.DisplayNames(["en"], { type: "language" }).of(lang.slice(0, 2));
    note.textContent = `This browser has no ${name} voice, so please read the messages below and answer by speaking. To hear them, open this page in Microsoft Edge.`;
    return new Promise((resolve) => setTimeout(resolve, Math.min(8000, 1500 + spoken.length * 40))); // time to read
  }
  for (const part of inParts(spoken, best)) if (live) await say(part, lang, best);
}

async function talk(messages) {
  for (const message of messages) {
    last = Math.max(last, message.id);
    if (message.author === "customer" || !live) continue;
    state.textContent = "Dellivery is speaking";
    line(message.text, false);
    await speak(message.speech, message.voice);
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
      const body = new URLSearchParams({ csrfmiddlewaretoken: token, text: heard, by_voice: "1" });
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
findVoice(voice); // load the voices before the customer answers
