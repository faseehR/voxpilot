// AudioWorklet: captures mic audio at the context rate, downsamples to 16 kHz
// mono PCM16 and posts 20 ms frames (320 samples) plus an RMS level for the UI.
class MicProcessor extends AudioWorkletProcessor {
  constructor(options) {
    super();
    this.targetRate = (options.processorOptions && options.processorOptions.targetRate) || 16000;
    this.ratio = sampleRate / this.targetRate;
    this.frameSize = Math.round(this.targetRate * 0.02);
    this.out = new Int16Array(this.frameSize);
    this.outIdx = 0;
    this.pos = 0; // fractional read position into the incoming stream
    this.carry = new Float32Array(0);
    this.levelAcc = 0;
    this.levelN = 0;
  }

  process(inputs) {
    const input = inputs[0] && inputs[0][0];
    if (!input) return true;

    // prepend leftover samples from the previous block
    const data = new Float32Array(this.carry.length + input.length);
    data.set(this.carry, 0);
    data.set(input, this.carry.length);

    while (this.pos + this.ratio <= data.length) {
      // box-filter average over the source window (cheap anti-aliasing)
      const start = Math.floor(this.pos);
      const end = Math.min(data.length, Math.floor(this.pos + this.ratio));
      let sum = 0;
      for (let i = start; i < end; i++) sum += data[i];
      const v = Math.max(-1, Math.min(1, sum / Math.max(1, end - start)));
      this.levelAcc += v * v;
      this.levelN++;
      this.out[this.outIdx++] = v < 0 ? v * 0x8000 : v * 0x7fff;
      this.pos += this.ratio;
      if (this.outIdx === this.frameSize) {
        const frame = this.out.slice(0);
        this.port.postMessage({ pcm: frame.buffer, level: Math.sqrt(this.levelAcc / this.levelN) }, [frame.buffer]);
        this.outIdx = 0;
        this.levelAcc = 0;
        this.levelN = 0;
      }
    }
    const consumed = Math.floor(this.pos);
    this.carry = data.slice(consumed);
    this.pos -= consumed;
    return true;
  }
}

registerProcessor("mic-processor", MicProcessor);
