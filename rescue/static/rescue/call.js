// Voice call in the browser. The microphone stays open, so the customer can talk at any time, also over us:
//   vad.js finds a turn -> one request turns it into text and gets the agent's answer -> the browser speaks it.
// Without the speech service we fall back to the browser's own recogniser: one side talks at a time.
const call = document.getElementById("call");
const state = document.getElementById("state");
const lines = document.getElementById("lines");
const answer = document.getElementById("answer");
const hang = document.getElementById("hang");
const meter = document.getElementById("meter");
const phrases = JSON.parse(document.getElementById("phrases").textContent);
const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
let duplex = call.dataset.stt === "1" && !!navigator.mediaDevices && !!window.AudioWorkletNode;
let live = false;
let last = 0;
let voice = call.dataset.voice;
let silences = 0;
let listener = null; // the browser's recogniser, only in the fallback
let mic = null; // { stream, context }
let detector = null;
let unsaid = []; // [{ text, lang, needed }]: what we still have to say. needed: they must hear it before a yes counts
let utterance = 0; // goes up when we are interrupted, which ends whatever was being said
let speaking = false;
let turns = 0; // spoken turns on their way to the server
let queue = Promise.resolve(); // turns are answered in the order they were spoken
let echoes = 0;
let idleSince = 0;

function line(text, mine) {
  const bubble = document.createElement("div");
  bubble.className = `bubble ${mine ? "right" : "left"}`;
  bubble.textContent = text;
  lines.append(bubble);
  lines.scrollTop = lines.scrollHeight;
}

function show() {
  if (!live) return;
  const customer = detector?.talking;
  state.textContent = customer ? "Listening…" : speaking ? (duplex ? "Dellivery is speaking. You can interrupt." : "Dellivery is speaking") : turns ? "One moment" : "Your turn, please speak";
  if (customer || speaking || turns) idleSince = performance.now();
}

// --- speaking ---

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

// Resolves to true when the sentence was spoken to the end, false when we were interrupted.
function say(sentence, lang, chosen, progress = () => {}) {
  const mine = utterance;
  return new Promise((resolve) => {
    const speech = new SpeechSynthesisUtterance(sentence);
    speech.lang = lang;
    if (chosen) speech.voice = chosen;
    const done = () => { clearTimeout(stuck); clearInterval(watch); resolve(mine === utterance && live); };
    const stuck = setTimeout(() => { speechSynthesis.cancel(); done(); }, 5000 + sentence.length * 150); // some browsers never report the end
    const watch = setInterval(() => { if (mine !== utterance || !live) done(); }, 50);
    speech.onboundary = (event) => progress(event.charIndex);
    speech.onend = speech.onerror = done;
    speechSynthesis.speak(speech);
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

async function plan(messages) {
  for (const message of messages) {
    last = Math.max(last, message.id);
    if (message.author === "customer") continue;
    line(message.text, false);
    // Emoji, links and the typed STOP hint make no sense out loud.
    const spoken = message.speech.replace(/https?:\S+/g, "").replace(/\p{Extended_Pictographic}/gu, "").replace(/\(.*?STOP.*?\)/g, "");
    const { best } = await findVoice(message.voice);
    // The plan ends with the question. After it comes only "say YES to confirm", and nobody waits for that.
    const question = spoken.lastIndexOf("?") + 1 || spoken.length;
    for (const text of inParts(spoken.slice(0, question), best)) unsaid.push({ text, lang: message.voice, needed: true });
    for (const text of inParts(spoken.slice(question), best)) unsaid.push({ text, lang: message.voice, needed: false });
  }
}

// Say what is left. An interrupted sentence stays in `unsaid`, so we can go on if it was only a cough.
async function speak() {
  if (speaking) return;
  const mine = utterance;
  speaking = true;
  while (live && unsaid.length && !detector?.talking) {
    show();
    const part = unsaid[0];
    const { best, missing } = await findVoice(part.lang);
    if (mine !== utterance) return; // interrupted: someone else decides what happens next
    warn(missing && part.lang);
    let at = 0;
    const finished = missing ? await read(part.text, mine) : await say(part.text, part.lang, best, (index) => { at = index; });
    if (!finished) {
      const begun = Math.max(...[". ", "? ", "! ", "। "].map((stop) => part.text.lastIndexOf(stop, at)));
      if (begun > 0) part.text = part.text.slice(begun + 2); // go on from this sentence, not from the top
      return;
    }
    unsaid.shift();
  }
  speaking = false;
  show();
}

function warn(lang) {
  const note = document.getElementById("no-voice");
  note.hidden = !lang;
  if (!lang) return;
  const name = new Intl.DisplayNames(["en"], { type: "language" }).of(lang.slice(0, 2));
  note.textContent = `This browser has no ${name} voice, so please read the messages below and answer by speaking. To hear them, open this page in Microsoft Edge.`;
}

async function read(text, mine) { // no voice for this language: leave time to read instead
  await new Promise((resolve) => setTimeout(resolve, Math.min(8000, 1000 + text.length * 40)));
  return mine === utterance && live;
}

function interrupt() {
  utterance += 1;
  speaking = false;
  speechSynthesis.cancel();
}

async function phrase(kind) {
  const { best, missing } = await findVoice(voice);
  if (missing || speaking || detector?.talking || !live) return;
  speaking = true;
  show();
  if (!await say(phrases[voice][kind], voice, best)) return;
  speaking = false;
  show();
}

// --- listening, with the microphone always open ---

async function openMic() {
  // "all" also removes the computer's own sound from the microphone where Chrome can; older ones read it as "yes".
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: { ideal: "all" }, noiseSuppression: true, autoGainControl: true, channelCount: 1 } })
    .catch((problem) => { if (problem.name === "NotAllowedError") throw problem; return navigator.mediaDevices.getUserMedia({ audio: true }); });
  let context, source;
  try {
    context = new AudioContext({ sampleRate: 16000 });
    source = context.createMediaStreamSource(stream);
  } catch { // Firefox wants the microphone's own rate
    context?.close();
    context = new AudioContext();
    source = context.createMediaStreamSource(stream);
  }
  mic = { stream, context };
  await context.audioWorklet.addModule(call.dataset.mic);
  await context.resume();
  detector = new TurnDetector(context.sampleRate);
  const node = new AudioWorkletNode(context, "mic");
  node.port.onmessage = ({ data }) => hear(data);
  source.connect(node);
  stream.getAudioTracks()[0].onended = () => { if (live) end("The microphone was disconnected. Please use the chat."); };
}

function hear(frame) {
  if (!live || !detector) return;
  const event = detector.push(frame, speaking);
  meter.style.setProperty("--level", Math.max(0, Math.min(1, (detector.level + 60) / 45)).toFixed(2));
  if (event === "start") {
    if (speaking) interrupt();
    show();
  }
  if (event === "end") {
    const wav = toWav(detector.audio, detector.rate);
    turns += 1;
    show();
    const spokenAt = performance.now();
    queue = queue.then(() => live && turn(wav, spokenAt)).finally(() => { turns -= 1; show(); });
  }
}

const token = () => document.cookie.match(/(?:^|; )csrftoken=([^;]+)/)?.[1] || call.dataset.csrf;

async function turn(wav, spokenAt) {
  const body = new FormData();
  body.set("csrfmiddlewaretoken", token());
  body.set("audio", wav, "turn.wav");
  body.set("over", unsaid.length ? "1" : "0");
  body.set("unheard", unsaid.some((part) => part.needed) ? "1" : "0"); // a "haan" now means "go on", not yes
  // Booking takes a few seconds when the TMS is slow. Say so instead of going quiet.
  let waiting = Promise.resolve();
  const filler = setTimeout(() => { waiting = phrase("wait"); }, 1800);
  try {
    const response = await fetch(`${call.dataset.turn}?after=${last}`, { method: "POST", body, signal: AbortSignal.timeout(90000) });
    clearTimeout(filler);
    if (response.status === 503) return await fallBack();
    if (!response.ok) throw new Error(response.status);
    const data = await response.json();
    await waiting;
    if (!live) return;
    if (data.dropped) {
      if (data.dropped === "echo") mindEcho();
      if (unsaid.length) speak(); // it was not an answer: go on where we stopped
      else if (wav.size > 44 + 32000) phrase("again");
      return;
    }
    silences = 0;
    interrupt();
    unsaid = []; // they answered; do not finish the old sentence
    voice = data.voice;
    line(data.heard, true);
    await plan(data.messages);
    if (!data.messages.some((m) => m.author !== "customer")) return end("Call ended");
    call.dataset.delay = Math.round(performance.now() - spokenAt);
    speak(); // not awaited: the next turn may arrive while we talk
  } catch {
    clearTimeout(filler);
    if (live) end("The line dropped. Please use the chat.");
  }
}

function mindEcho() {
  echoes += 1;
  detector.strict = echoes * 8;
  if (echoes === 2) {
    const note = document.getElementById("no-voice");
    note.hidden = false;
    note.textContent = "The microphone hears our own voice. Earphones or a lower volume will help.";
  }
}

// A person who says nothing: ask twice, then hang up.
setInterval(() => {
  if (!live || !duplex || !detector || speaking || turns || detector.talking) return;
  if (unsaid.length) return speak();
  if (performance.now() - idleSince < 10000) return;
  silences += 1;
  idleSince = performance.now();
  if (silences > 2) end("We could not hear you. Please reply in the chat.");
  else phrase("there");
}, 500);

// --- fallback: the browser's own recogniser, one side at a time ---

async function fallBack() {
  closeMic();
  duplex = false;
  if (!Recognition) return end("Speech recognition is busy. Please use the chat.");
  unsaid = [];
  await phrase("again");
  listen();
}

function listen() {
  if (!live) return;
  show();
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
      const body = new URLSearchParams({ csrfmiddlewaretoken: token(), text: heard, by_voice: "1" });
      const response = await fetch(`${call.dataset.url}?after=${last}`, { method: "POST", body, signal: AbortSignal.timeout(90000) });
      if (!response.ok) throw new Error(response.status);
      const data = await response.json();
      voice = data.voice;
      await plan(data.messages);
      if (data.messages.every((m) => m.author === "customer")) return end("Call ended");
      await speak();
      listen();
    } catch { end("The line dropped. Please use the chat."); }
  };
  listener.start();
}

// --- picking up and hanging up ---

function closeMic() {
  mic?.stream.getTracks().forEach((track) => { track.onended = null; track.stop(); });
  mic?.context.close();
  mic = detector = null;
  meter.style.setProperty("--level", 0);
}

function end(reason) {
  live = false;
  interrupt();
  unsaid = [];
  listener?.abort();
  closeMic();
  state.textContent = reason;
  answer.disabled = false;
  answer.textContent = "Call again";
  hang.disabled = true;
}

answer.addEventListener("click", async () => {
  if (!duplex && !Recognition) { state.textContent = "This browser cannot listen. Please use Chrome or Edge, or the chat."; return; }
  live = true;
  silences = echoes = 0;
  unsaid = [];
  answer.disabled = true;
  hang.disabled = false;
  state.textContent = "Connecting";
  try {
    const news = fetch(call.dataset.url, { signal: AbortSignal.timeout(20000) }).then((r) => r.json());
    news.catch(() => {}); // reported below
    if (duplex) {
      try { await openMic(); } catch (problem) {
        if (problem.name === "NotAllowedError") return end("Microphone access was refused. Please use the chat.");
        closeMic();
        if (!Recognition) return end("No microphone found. Please use the chat.");
        duplex = false;
      }
    }
    const data = await news;
    if (!live) return closeMic(); // hung up while we were connecting
    voice = data.voice;
    last = Math.max(0, ...data.messages.map((m) => m.id));
    idleSince = performance.now();
    await plan(data.messages.filter((m) => m.author !== "customer").slice(-1));
    await speak();
    if (!duplex) listen();
  } catch { end("Could not connect. Please try again."); }
});
hang.addEventListener("click", () => end("Call ended"));
addEventListener("pagehide", () => { if (live) end("Call ended"); });
findVoice(voice); // load the voices before the customer answers
