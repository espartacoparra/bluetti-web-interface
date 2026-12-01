// Minimal canvas charts with no dependencies. Colors come from CSS variables.

const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

// Sizes the canvas backing store to its CSS box, scaled for high-DPI screens.
function prepare(canvas) {
  const dpr = window.devicePixelRatio || 1;
  const w = Math.max(200, canvas.clientWidth);
  const h = canvas.clientHeight || Math.round(w * 0.4);
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  return { ctx, w, h };
}

const PAD = { top: 12, right: 12, bottom: 24, left: 40 };

function drawAxes(ctx, w, h, yMin, yMax, yTicks, xLabels) {
  ctx.strokeStyle = css("--grid");
  ctx.fillStyle = css("--muted");
  ctx.font = "11px system-ui, sans-serif";
  ctx.lineWidth = 1;
  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  for (let i = 0; i <= yTicks; i++) {
    const value = yMin + ((yMax - yMin) * i) / yTicks;
    const y = yFor(value, yMin, yMax, h);
    ctx.beginPath();
    ctx.moveTo(PAD.left, y);
    ctx.lineTo(w - PAD.right, y);
    ctx.stroke();
    ctx.fillText(String(Math.round(value)), PAD.left - 6, y);
  }
  ctx.textAlign = "center";
  ctx.textBaseline = "top";
  for (const { x, label } of xLabels) {
    ctx.fillText(label, x, h - PAD.bottom + 6);
  }
}

const yFor = (v, yMin, yMax, h) =>
  PAD.top + (h - PAD.top - PAD.bottom) * (1 - (v - yMin) / (yMax - yMin || 1));

// series: [{ name, color, points: [{ t, v }] }], time range [tMin, tMax].
export function drawLines(canvas, { series, tMin, tMax, yMin = 0, yMax, yTicks = 4, timeLabel }) {
  const { ctx, w, h } = prepare(canvas);
  const max = yMax ?? Math.max(1, ...series.flatMap((s) => s.points.map((p) => p.v)));
  const xFor = (t) => PAD.left + ((w - PAD.left - PAD.right) * (t - tMin)) / (tMax - tMin || 1);
  const xLabels = [0, 0.25, 0.5, 0.75, 1].map((f) => ({
    x: PAD.left + (w - PAD.left - PAD.right) * f,
    label: timeLabel(tMin + (tMax - tMin) * f),
  }));
  drawAxes(ctx, w, h, yMin, max, yTicks, xLabels);

  for (const s of series) {
    if (s.points.length < 2) continue;
    ctx.strokeStyle = s.color;
    ctx.lineWidth = 2;
    ctx.lineJoin = "round";
    ctx.beginPath();
    s.points.forEach((p, i) => {
      const x = xFor(p.t);
      const y = yFor(p.v, yMin, max, h);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();
  }
}

// Stacked bars: bars = [{ label, segments: [{ color, value }] }].
export function drawBars(canvas, { bars, unit = "Wh" }) {
  const { ctx, w, h } = prepare(canvas);
  const totals = bars.map((b) => b.segments.reduce((sum, s) => sum + s.value, 0));
  const max = Math.max(1, ...totals);
  drawAxes(ctx, w, h, 0, max, 4, []);
  const slot = (w - PAD.left - PAD.right) / Math.max(1, bars.length);
  const barW = Math.min(48, slot * 0.6);
  ctx.textAlign = "center";
  ctx.textBaseline = "top";
  ctx.fillStyle = css("--muted");
  bars.forEach((bar, i) => {
    const cx = PAD.left + slot * (i + 0.5);
    let base = yFor(0, 0, max, h);
    for (const seg of bar.segments) {
      const top = yFor(
        bar.segments.slice(0, bar.segments.indexOf(seg) + 1).reduce((s, x) => s + x.value, 0),
        0,
        max,
        h,
      );
      ctx.fillStyle = seg.color;
      ctx.fillRect(cx - barW / 2, top, barW, base - top);
      base = top;
    }
    ctx.fillStyle = css("--muted");
    ctx.fillText(bar.label, cx, h - PAD.bottom + 6);
  });
  ctx.textAlign = "left";
  ctx.fillText(unit, PAD.left, 0);
}
