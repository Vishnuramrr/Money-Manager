class VoiceCapture extends AudioWorkletProcessor {
  constructor({ processorOptions }) {
    super();
    this.samples = new Float32Array(sampleRate * processorOptions.seconds);
    this.frames = 0;
    this.port.onmessage = () => this.finish();
  }

  finish() {
    if (!this.samples) return;
    const buffer = this.samples.buffer;
    this.samples = null;
    this.port.postMessage({ buffer, frames: this.frames, rate: sampleRate }, [buffer]);
  }

  process([channels]) {
    if (!this.samples) return false;
    if (!channels?.length) return true;
    const frames = Math.min(channels[0].length, this.samples.length - this.frames);
    for (let index = 0; index < frames; index++) {
      let sum = 0;
      for (const channel of channels) sum += channel[index];
      this.samples[this.frames++] = sum / channels.length;
    }
    if (this.frames === this.samples.length) this.finish();
    return Boolean(this.samples);
  }
}

registerProcessor('voice-capture', VoiceCapture);
