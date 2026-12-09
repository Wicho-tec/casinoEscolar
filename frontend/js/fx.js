/* ============================================================================
   ROYAL STAKE MX - Motor de Partículas HTML5 Canvas (Monedas de Oro y Destellos Neon)
   Dispara efectos visuales de celebración al ganar en Blackjack, Slots, Deportes o Recargas.
   ============================================================================ */

window.CasinoFX = (function () {
  let canvas = null;
  let ctx = null;
  let particles = [];
  let animId = null;

  function ensureCanvas() {
    if (canvas) return;
    canvas = document.createElement("canvas");
    canvas.id = "casino-fx-canvas";
    canvas.style.cssText =
      "position:fixed;inset:0;width:100vw;height:100vh;pointer-events:none;z-index:999;";
    document.body.appendChild(canvas);
    ctx = canvas.getContext("2d");
    resize();
    window.addEventListener("resize", resize);
  }

  function resize() {
    if (!canvas) return;
    canvas.width = window.innerWidth;
    canvas.height = window.innerHeight;
  }

  function spawnBurst(intensity = 55) {
    ensureCanvas();
    const cx = window.innerWidth * 0.5;
    const cy = window.innerHeight * 0.42;
    const palette = ["#00e701", "#ffbe0b", "#ffd43b", "#38bdf8", "#1475e1", "#ffffff"];

    for (let i = 0; i < intensity; i++) {
      const angle = Math.random() * Math.PI * 2;
      const speed = 3 + Math.random() * 11;
      const isCoin = i % 3 === 0;
      particles.push({
        x: cx + (Math.random() - 0.5) * 120,
        y: cy + (Math.random() - 0.5) * 60,
        vx: Math.cos(angle) * speed,
        vy: Math.sin(angle) * speed - (3 + Math.random() * 5),
        gravity: 0.24 + Math.random() * 0.1,
        size: isCoin ? 8 + Math.random() * 5 : 4 + Math.random() * 5,
        isCoin,
        rot: Math.random() * Math.PI,
        vRot: (Math.random() - 0.5) * 0.22,
        color: palette[Math.floor(Math.random() * palette.length)],
        alpha: 1,
        decay: 0.011 + Math.random() * 0.009,
      });
    }

    if (!animId) {
      loop();
    }
  }

  function loop() {
    if (!ctx || !canvas) return;
    ctx.clearRect(0, 0, canvas.width, canvas.height);

    for (let i = particles.length - 1; i >= 0; i--) {
      const p = particles[i];
      p.x += p.vx;
      p.y += p.vy;
      p.vy += p.gravity;
      p.vx *= 0.99;
      p.rot += p.vRot;
      p.alpha -= p.decay;

      if (p.alpha <= 0 || p.y > canvas.height + 40) {
        particles.splice(i, 1);
        continue;
      }

      ctx.save();
      ctx.globalAlpha = Math.max(0, p.alpha);
      ctx.translate(p.x, p.y);
      ctx.rotate(p.rot);

      if (p.isCoin) {
        const scaleX = Math.max(0.25, Math.abs(Math.cos(p.rot * 2)));
        ctx.scale(scaleX, 1);
        ctx.beginPath();
        ctx.arc(0, 0, p.size, 0, Math.PI * 2);
        ctx.fillStyle = "#ffbe0b";
        ctx.fill();
        ctx.lineWidth = 2;
        ctx.strokeStyle = "#fff3bf";
        ctx.stroke();
      } else {
        ctx.fillStyle = p.color;
        ctx.fillRect(-p.size / 2, -p.size / 2, p.size, p.size * 0.65);
      }
      ctx.restore();
    }

    if (particles.length > 0) {
      animId = requestAnimationFrame(loop);
    } else {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      animId = null;
    }
  }

  return {
    celebrateSmall() {
      spawnBurst(38);
    },
    celebrateBig() {
      spawnBurst(95);
      setTimeout(() => spawnBurst(65), 240);
    },
  };
})();
