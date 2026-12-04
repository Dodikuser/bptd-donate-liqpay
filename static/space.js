// Анімоване зоряне небо з мерехтінням і падаючими зірками.
(() => {
  const c = document.getElementById("stars");
  if (!c) return;
  const ctx = c.getContext("2d");
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let w, h, stars = [], meteors = [];

  function resize() {
    const dpr = window.devicePixelRatio || 1;
    w = innerWidth; h = innerHeight;
    c.width = w * dpr; c.height = h * dpr; c.style.width = w + "px"; c.style.height = h + "px";
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const n = Math.round(w * h / 2600);
    const tints = ["#ffffff", "#cfe0ff", "#fff3c4", "#bfe9ff"];
    stars = Array.from({ length: n }, () => ({
      x: Math.random() * w, y: Math.random() * h,
      r: Math.random() * 1.3 + 0.2, a: Math.random(), s: Math.random() * 0.02 + 0.004,
      col: tints[Math.floor(Math.random() * tints.length)],
    }));
  }

  function frame() {
    ctx.clearRect(0, 0, w, h);
    for (const s of stars) {
      s.a += s.s; const o = 0.35 + 0.65 * Math.abs(Math.sin(s.a));
      ctx.globalAlpha = o; ctx.fillStyle = s.col;
      ctx.beginPath(); ctx.arc(s.x, s.y, s.r, 0, Math.PI * 2); ctx.fill();
    }
    if (Math.random() < 0.006 && meteors.length < 2)
      meteors.push({ x: Math.random() * w * 0.8 + w * 0.2, y: Math.random() * h * 0.4, l: 0 });
    for (const m of meteors) {
      m.l += 14; const x2 = m.x - m.l, y2 = m.y + m.l * 0.45;
      const g = ctx.createLinearGradient(m.x - m.l + 140, m.y + (m.l - 140) * 0.45, x2, y2);
      g.addColorStop(0, "rgba(255,255,255,0)"); g.addColorStop(1, "rgba(255,255,255,.9)");
      ctx.globalAlpha = 1; ctx.strokeStyle = g; ctx.lineWidth = 1.6;
      ctx.beginPath(); ctx.moveTo(m.x - m.l + 140, m.y + (m.l - 140) * 0.45); ctx.lineTo(x2, y2); ctx.stroke();
    }
    meteors = meteors.filter(m => m.x - m.l > -200 && m.y + m.l * 0.45 < h + 200);
    ctx.globalAlpha = 1;
    if (!reduce) requestAnimationFrame(frame);
  }

  addEventListener("resize", resize);
  resize(); frame();
})();
