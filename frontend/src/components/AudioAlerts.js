// Browser Web Audio API Synthesizer - Zero External Assets Required

let audioCtx = null;
let activeNodes = [];
let activeTimers = [];

function getAudioContext() {
  if (typeof window === "undefined") return null;
  if (!audioCtx) {
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (AudioContextClass) {
      audioCtx = new AudioContextClass();
    }
  }
  if (audioCtx && audioCtx.state === "suspended") {
    audioCtx.resume().catch(() => {});
  }
  return audioCtx;
}

function clearActiveAudio() {
  for (const timerId of activeTimers) {
    clearTimeout(timerId);
  }
  activeTimers = [];

  for (const node of activeNodes) {
    try {
      node.stop();
    } catch {}
    try {
      node.disconnect();
    } catch {}
  }
  activeNodes = [];
}

function playBuzzerPulse(ctx, startTime, duration, freqA, freqB, volume = 0.22) {
  const osc1 = ctx.createOscillator();
  const osc2 = ctx.createOscillator();
  const gain = ctx.createGain();

  // Dual detuned square/sawtooth waves create a piercing industrial buzzer timbre
  osc1.type = "sawtooth";
  osc2.type = "square";

  osc1.frequency.setValueAtTime(freqA, startTime);
  osc2.frequency.setValueAtTime(freqB, startTime);

  gain.gain.setValueAtTime(0.001, startTime);
  gain.gain.linearRampToValueAtTime(volume, startTime + 0.015);
  gain.gain.setValueAtTime(volume, startTime + duration - 0.025);
  gain.gain.exponentialRampToValueAtTime(0.001, startTime + duration);

  osc1.connect(gain);
  osc2.connect(gain);
  gain.connect(ctx.destination);

  osc1.start(startTime);
  osc2.start(startTime);
  osc1.stop(startTime + duration);
  osc2.stop(startTime + duration);

  activeNodes.push(osc1, osc2);
}

export const soundManager = {
  muted: false,

  unlock() {
    getAudioContext();
  },

  setMuted(val) {
    this.muted = !!val;
    localStorage.setItem("saraathi_muted", this.muted ? "1" : "0");
    if (this.muted) {
      this.stopBuzzer();
    }
  },

  isMuted() {
    if (this.muted) return true;
    return localStorage.getItem("saraathi_muted") === "1";
  },

  stopBuzzer() {
    clearActiveAudio();
  },

  // Subtle sonar blip for data refresh / unmute
  playSonar() {
    if (this.isMuted()) return;
    try {
      const ctx = getAudioContext();
      if (!ctx) return;
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();

      osc.type = "sine";
      osc.frequency.setValueAtTime(880, ctx.currentTime);
      osc.frequency.exponentialRampToValueAtTime(440, ctx.currentTime + 0.12);

      gain.gain.setValueAtTime(0.05, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.12);

      osc.connect(gain);
      gain.connect(ctx.destination);

      osc.start();
      osc.stop(ctx.currentTime + 0.12);
    } catch {}
  },

  // High-tech chime when resolving an incident or safe scan
  playResolve() {
    if (this.isMuted()) return;
    try {
      const ctx = getAudioContext();
      if (!ctx) return;

      const now = ctx.currentTime;
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();

      osc.type = "triangle";
      osc.frequency.setValueAtTime(523.25, now); // C5
      osc.frequency.setValueAtTime(659.25, now + 0.08); // E5
      osc.frequency.setValueAtTime(783.99, now + 0.16); // G5

      gain.gain.setValueAtTime(0.09, now);
      gain.gain.exponentialRampToValueAtTime(0.001, now + 0.35);

      osc.connect(gain);
      gain.connect(ctx.destination);

      osc.start(now);
      osc.stop(now + 0.35);
    } catch {}
  },

  /**
   * Loud multi-pulse emergency buzzer for Fire, Smoke, and Violence detections.
   * Distinct cadence & pitch per hazard type.
   */
  playBuzzer(eventType = "violence_detected") {
    if (this.isMuted()) return;
    try {
      const ctx = getAudioContext();
      if (!ctx) return;

      clearActiveAudio();
      const now = ctx.currentTime + 0.02;

      if (eventType === "fire_detected") {
        // Rapid 4-pulse high-urgency fire buzzer
        for (let i = 0; i < 4; i++) {
          const t = now + i * 0.24;
          const freqA = i % 2 === 0 ? 960 : 760;
          const freqB = i % 2 === 0 ? 480 : 380;
          playBuzzerPulse(ctx, t, 0.18, freqA, freqB, 0.24);
        }
      } else if (eventType === "smoke_detected") {
        // 3-pulse mid-frequency smoke warning buzzer
        for (let i = 0; i < 3; i++) {
          const t = now + i * 0.32;
          playBuzzerPulse(ctx, t, 0.22, 680, 340, 0.20);
        }
      } else {
        // Violence / abnormal activity: 3 sharp dual-tone buzzer blasts
        for (let i = 0; i < 3; i++) {
          const t = now + i * 0.30;
          const freqA = i % 2 === 0 ? 860 : 640;
          const freqB = i % 2 === 0 ? 430 : 320;
          playBuzzerPulse(ctx, t, 0.22, freqA, freqB, 0.24);
        }
      }
    } catch {}
  },

  // Backward-compatible alias
  playEmergency(eventType = "violence_detected") {
    this.playBuzzer(eventType);
  },
};
