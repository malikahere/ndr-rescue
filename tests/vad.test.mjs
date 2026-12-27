// Turn-taking on made-up sound. Run with: node --test tests/vad.test.mjs
import assert from "node:assert";
import { createRequire } from "node:module";
import { test } from "node:test";

const { TurnDetector, toWav } = createRequire(import.meta.url)("../rescue/static/rescue/vad.js");
const RATE = 16000;

// parts: [milliseconds, loudness in dB, is the agent talking?]
function play(parts, detector = new TurnDetector(RATE)) {
  const events = [];
  let now = 0;
  for (const [ms, db, weTalk] of parts) {
    for (let t = 0; t < ms; t += 20) {
      const loud = 10 ** (db / 20) * Math.SQRT2;
      const frame = Float32Array.from({ length: RATE / 50 }, (_, i) => loud * Math.sin((2 * Math.PI * 200 * i) / RATE));
      now += 20;
      const event = detector.push(frame, !!weTalk);
      if (event) events.push([event, now]);
    }
  }
  return { events, detector };
}
const names = (result) => result.events.map(([name]) => name);

test("a sentence is one turn, answered about 0.65 s after it ends", () => {
  const { events, detector } = play([[1000, -60], [1500, -25], [1000, -60]]);
  assert.deepEqual(events.map(([n]) => n), ["start", "end"]);
  assert.ok(events[0][1] - 1000 <= 140, `noticed after ${events[0][1] - 1000} ms`);
  assert.ok(Math.abs(events[1][1] - 2500 - 650) <= 40);
  const seconds = detector.audio.length / 50;
  assert.ok(seconds > 2.3 && seconds < 2.7, `${seconds} s kept: the words and a little before them`);
});
test("a pause to think does not end the turn", () => {
  assert.deepEqual(names(play([[600, -60], [700, -25], [450, -60], [700, -25], [900, -60]])), ["start", "end"]);
});
test("a click or a noisy street is not a turn", () => {
  assert.deepEqual(names(play([[600, -60], [60, -15], [900, -60]])), []);
  assert.deepEqual(names(play([[8000, -44]])).length % 2, 0);
  const street = new TurnDetector(RATE);
  for (let i = 0; i < 3; i += 1) play([[8000, -44]], street);
  assert.deepEqual(names(play([[4000, -44], [1200, -24], [900, -44]], street)), ["start", "end"]);
});
test("a quiet speaker is heard", () => {
  assert.deepEqual(names(play([[1000, -68], [1000, -45], [900, -68]])), ["start", "end"]);
});
test("our own voice coming back does not interrupt us, the customer does", () => {
  assert.deepEqual(names(play([[500, -60], [5000, -38, true]])), []);
  const { events } = play([[500, -60], [2000, -38, true], [800, -20, true]]);
  assert.equal(events[0][0], "start");
  assert.ok(events[0][1] - 2500 <= 300, `interrupted after ${events[0][1] - 2500} ms`);
});
test("a cough while we talk does not interrupt us", () => {
  assert.deepEqual(names(play([[500, -60], [2000, -60, true], [160, -20, true], [2000, -60, true]])), []);
});
test("endless noise cannot block the line", () => {
  assert.deepEqual(names(play([[500, -60], [21000, -30], [3000, -30]])), ["start", "end"]);
});
test("sound is packed as 16 kHz mono WAV whatever the microphone's rate", async () => {
  const bytes = Buffer.from(await toWav([new Float32Array(48000).fill(0.5)], 48000).arrayBuffer());
  assert.equal(bytes.toString("latin1", 0, 4), "RIFF");
  assert.equal(bytes.length, 44 + 32000);
  assert.ok(Math.abs(bytes.readInt16LE(1000) - 16383) < 3);
});
