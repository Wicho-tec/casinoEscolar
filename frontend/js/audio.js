/* Sintetizador ligero Web Audio API para efectos de casino (sin archivos pesados externos) */

window.CasinoAudio = (function () {
  let ctx = null;
  let enabled = true;

  function ensureCtx() {
    if (!enabled) return null;
    if (!ctx) {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (AudioCtx) ctx = new AudioCtx();
    }
    if (ctx && ctx.state === "suspended") {
      ctx.resume().catch(() => {});
    }
    return ctx;
  }

  function tone(freq, duration, type = "sine", gainVal = 0.08, delay = 0) {
    const ac = ensureCtx();
    if (!ac) return;
    const now = ac.currentTime + delay;
    const osc = ac.createOscillator();
    const gain = ac.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, now);
    gain.gain.setValueAtTime(gainVal, now);
    gain.gain.exponentialRampToValueAtTime(0.0001, now + duration);
    osc.connect(gain);
    gain.connect(ac.destination);
    osc.start(now);
    osc.stop(now + duration);
  }

  return {
    toggle() {
      enabled = !enabled;
      return enabled;
    },
    isEnabled() {
      return enabled;
    },
    chip() {
      tone(980, 0.06, "triangle", 0.08);
      tone(1420, 0.05, "sine", 0.05, 0.03);
    },
    card() {
      tone(340, 0.07, "triangle", 0.07);
    },
    reelTick(step = 0) {
      tone(240 + step * 55, 0.05, "square", 0.035);
    },
    win() {
      tone(523.25, 0.12, "triangle", 0.09, 0);
      tone(659.25, 0.12, "triangle", 0.09, 0.1);
      tone(783.99, 0.22, "triangle", 0.11, 0.2);
    },
    bigWin() {
      [523.25, 659.25, 783.99, 1046.5].forEach((f, idx) => {
        tone(f, 0.18, "sawtooth", 0.07, idx * 0.09);
      });
    },
    lose() {
      tone(260, 0.14, "sine", 0.06, 0);
      tone(195, 0.2, "sine", 0.06, 0.12);
    },
  };
})();
