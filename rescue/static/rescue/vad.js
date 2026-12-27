// Turn-taking: finds where the customer starts and stops talking. Pure logic, no microphone in here,
// so tests/vad.test.mjs can run it on made-up sound. Levels are in decibels (0 = as loud as it gets).
const TURN = {
  above: 12, // speech is this much louder than the room
  aboveEcho: 9, // and, while we talk, this much louder than our own voice coming back
  start: 100, // ms of voice that count as speaking
  startOver: 220, // ms needed to interrupt us: a cough or a click must not
  end: 650, // ms of quiet that end a turn: shorter cuts people off, longer feels slow
  before: 300, // ms kept from before the start, so the first sound is not lost
  longest: 20000,
};

class TurnDetector {
  constructor(rate = 16000) {
    this.rate = rate;
    this.noise = -55;
    this.strict = 0; // raised when our own voice got through
    this.reset();
  }

  reset() {
    this.talking = false;
    this.voiced = this.quiet = this.length = this.ourTime = 0;
    this.echo = -90;
    this.frames = [];
  }

  // One short frame of sound. weTalk: is the agent speaking right now? Returns "start", "end" or "".
  push(frame, weTalk) {
    const ms = (frame.length / this.rate) * 1000;
    let sum = 0;
    for (const x of frame) sum += x * x;
    const level = (this.level = Math.max(-90, 10 * Math.log10(sum / frame.length + 1e-9)));
    this.frames.push(frame);
    this.length += ms;
    if (this.talking) return this.whileTalking(level, ms);

    if (!weTalk) { this.ourTime = 0; this.echo = -90; }
    const learning = weTalk && (this.ourTime += ms) < 300; // first hear how loud we are ourselves
    let bar = Math.max(-50, this.noise + TURN.above);
    if (weTalk) bar = Math.max(bar, this.echo + TURN.aboveEcho) + this.strict;
    const loud = level > bar && !learning;
    this.voiced = loud ? this.voiced + ms : Math.max(0, this.voiced - ms);
    if (weTalk && !loud && level > this.echo) this.echo += (level - this.echo) * (learning ? 0.5 : 0.1);
    if (!weTalk && !loud) this.noise += (level - this.noise) * (level < this.noise ? 0.3 : 0.03);
    this.noise = Math.min(-32, Math.max(-75, this.noise));

    if (this.voiced >= (weTalk ? TURN.startOver : TURN.start)) {
      this.talking = true;
      this.quiet = 0;
      this.softest = 0;
      return "start";
    }
    while (this.length > TURN.before + this.voiced * 2) this.length -= (this.frames.shift().length / this.rate) * 1000;
    return "";
  }

  whileTalking(level, ms) {
    this.softest = Math.min(this.softest, level);
    this.quiet = level < Math.max(-54, this.noise + TURN.above - 5) ? this.quiet + ms : 0;
    const tooLong = this.length >= TURN.longest;
    if (this.quiet < TURN.end && !tooLong) return "";
    if (tooLong) this.noise = Math.min(-32, this.softest); // a fan was switched on: that is the room now
    this.audio = this.frames;
    this.reset();
    return "end";
  }
}

// 16-bit mono WAV at 16 kHz: what the speech service expects, small enough for a phone line.
function toWav(frames, rate) {
  const all = new Float32Array(frames.reduce((n, f) => n + f.length, 0));
  let at = 0;
  for (const f of frames) { all.set(f, at); at += f.length; }
  const step = rate / 16000;
  const count = Math.floor(all.length / step);
  const view = new DataView(new ArrayBuffer(44 + count * 2));
  const word = (offset, text) => [...text].forEach((c, i) => view.setUint8(offset + i, c.charCodeAt(0)));
  word(0, "RIFF"); view.setUint32(4, 36 + count * 2, true); word(8, "WAVEfmt "); view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); view.setUint16(22, 1, true); view.setUint32(24, 16000, true); view.setUint32(28, 32000, true);
  view.setUint16(32, 2, true); view.setUint16(34, 16, true); word(36, "data"); view.setUint32(40, count * 2, true);
  for (let i = 0; i < count; i += 1) {
    let sum = 0, n = 0; // the average of the samples we merge, so high notes do not turn into hiss
    for (let j = Math.floor(i * step); j < Math.floor((i + 1) * step) || !n; j += 1) { sum += all[j]; n += 1; }
    view.setInt16(44 + i * 2, Math.max(-1, Math.min(1, sum / n)) * 32767, true);
  }
  return new Blob([view], { type: "audio/wav" });
}

if (typeof module !== "undefined") module.exports = { TurnDetector, toWav, TURN };
