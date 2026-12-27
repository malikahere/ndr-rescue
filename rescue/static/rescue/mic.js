// Runs on the browser's audio thread and passes the microphone on in frames of about 20 ms.
registerProcessor("mic", class extends AudioWorkletProcessor {
  constructor() {
    super();
    this.frame = new Float32Array(Math.round(sampleRate / 50));
    this.filled = 0;
  }
  process([[input]]) {
    for (const x of input || []) {
      this.frame[this.filled++] = x;
      if (this.filled === this.frame.length) { this.port.postMessage(this.frame.slice()); this.filled = 0; }
    }
    return true;
  }
});
