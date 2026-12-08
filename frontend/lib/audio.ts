// Browser audio I/O: low-latency mic capture and gapless, flushable playback.

export class MicCapture {
  private ctx: AudioContext | null = null;
  private stream: MediaStream | null = null;
  private node: AudioWorkletNode | null = null;
  muted = false;

  constructor(
    private onFrame: (pcm: ArrayBuffer) => void,
    private onLevel: (rms: number) => void,
    private targetRate = 16000,
  ) {}

  async start() {
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: true, // critical: keeps the agent's own voice from triggering barge-in
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
    this.ctx = new AudioContext({ latencyHint: "interactive" });
    await this.ctx.audioWorklet.addModule("/mic-processor.js");
    const src = this.ctx.createMediaStreamSource(this.stream);
    this.node = new AudioWorkletNode(this.ctx, "mic-processor", {
      processorOptions: { targetRate: this.targetRate },
    });
    this.node.port.onmessage = (e: MessageEvent<{ pcm: ArrayBuffer; level: number }>) => {
      this.onLevel(this.muted ? 0 : e.data.level);
      if (!this.muted) this.onFrame(e.data.pcm);
    };
    src.connect(this.node);
    // Worklet must be pulled by the graph; route to a muted gain so nothing is audible.
    const sink = this.ctx.createGain();
    sink.gain.value = 0;
    this.node.connect(sink).connect(this.ctx.destination);
  }

  async stop() {
    this.node?.disconnect();
    this.stream?.getTracks().forEach((t) => t.stop());
    await this.ctx?.close().catch(() => {});
    this.ctx = this.node = this.stream = null;
  }
}

export class PcmPlayer {
  private ctx: AudioContext;
  private gain: GainNode;
  private analyser: AnalyserNode;
  private nextTime = 0;
  private sources = new Set<AudioBufferSourceNode>();
  private duckTimer: ReturnType<typeof setTimeout> | null = null;

  constructor(private sampleRate = 24000) {
    this.ctx = new AudioContext({ sampleRate, latencyHint: "interactive" });
    this.gain = this.ctx.createGain();
    this.analyser = this.ctx.createAnalyser();
    this.analyser.fftSize = 256;
    this.gain.connect(this.analyser).connect(this.ctx.destination);
  }

  async resume() {
    if (this.ctx.state !== "running") await this.ctx.resume();
  }

  get playing() {
    return this.sources.size > 0;
  }

  enqueue(pcm: ArrayBuffer) {
    const i16 = new Int16Array(pcm);
    if (!i16.length) return;
    const f32 = new Float32Array(i16.length);
    for (let i = 0; i < i16.length; i++) f32[i] = i16[i] / 0x8000;
    const buf = this.ctx.createBuffer(1, f32.length, this.sampleRate);
    buf.copyToChannel(f32, 0);
    const src = this.ctx.createBufferSource();
    src.buffer = buf;
    src.connect(this.gain);
    const now = this.ctx.currentTime;
    // small jitter buffer when (re)starting, then schedule back-to-back for gapless audio
    if (this.nextTime < now + 0.01) this.nextTime = now + 0.04;
    src.start(this.nextTime);
    this.nextTime += buf.duration;
    this.sources.add(src);
    src.onended = () => this.sources.delete(src);
  }

  /** Barge-in: drop everything queued, instantly. */
  flush() {
    for (const s of this.sources) {
      try {
        s.stop();
      } catch {}
    }
    this.sources.clear();
    this.nextTime = 0;
    this.restoreVolume();
  }

  /** User started speaking: lower agent volume until barge-in is confirmed or rejected. */
  duck() {
    this.gain.gain.setTargetAtTime(0.25, this.ctx.currentTime, 0.03);
    if (this.duckTimer) clearTimeout(this.duckTimer);
    this.duckTimer = setTimeout(() => this.restoreVolume(), 900);
  }

  restoreVolume() {
    if (this.duckTimer) clearTimeout(this.duckTimer);
    this.duckTimer = null;
    this.gain.gain.setTargetAtTime(1, this.ctx.currentTime, 0.05);
  }

  level(): number {
    const data = new Uint8Array(this.analyser.frequencyBinCount);
    this.analyser.getByteTimeDomainData(data);
    let sum = 0;
    for (const v of data) sum += ((v - 128) / 128) ** 2;
    return Math.sqrt(sum / data.length);
  }

  async close() {
    this.flush();
    await this.ctx.close().catch(() => {});
  }
}

/** Downscale an image file to a JPEG data URL (keeps WS payloads and vision costs small). */
export async function imageToDataUrl(file: File, maxSide = 1024): Promise<string> {
  const bmp = await createImageBitmap(file);
  const scale = Math.min(1, maxSide / Math.max(bmp.width, bmp.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(bmp.width * scale);
  canvas.height = Math.round(bmp.height * scale);
  canvas.getContext("2d")!.drawImage(bmp, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL("image/jpeg", 0.85);
}
