// round-03.mjs — 从 computed transform 采真实位移曲线 → 求缓动 → 等分抽帧
const task = await taskSpace("motion-capture-card-theater");
const page = task.page("p1");
const out = {};

await page.cdp("Emulation.setDeviceMetricsOverride", {
  width: 1920, height: 1080, deviceScaleFactor: 1, mobile: false,
});

// 1) 真实位移曲线
out.curve = await page.evaluate(() => {
  return new Promise((resolve) => {
    const wrap = document.querySelector(".swiper-wrapper");
    const sw = document.querySelector(".swiper").swiper;
    const readTx = () => {
      const t = getComputedStyle(wrap).transform;
      if (t === "none") return 0;
      const m = t.match(/matrix3d\(([^)]+)\)/);
      if (m) return parseFloat(m[1].split(",")[12]);
      const m2 = t.match(/matrix\(([^)]+)\)/);
      return m2 ? parseFloat(m2[1].split(",")[4]) : 0;
    };
    sw.slideTo(0, 0);
    const out = { pts: [], speed: sw.params.speed, cssTransition: getComputedStyle(wrap).transitionDuration };
    const t0 = performance.now();
    let started = false;
    const tick = () => {
      const t = performance.now() - t0;
      if (t > 40 && !started) { started = true; sw.slideNext(); }
      out.pts.push([Math.round(t), Math.round(readTx() * 100) / 100]);
      if (t < 900) requestAnimationFrame(tick);
      else resolve(out);
    };
    requestAnimationFrame(tick);
    setTimeout(() => resolve(out), 1800);
  });
});

const pts = out.curve.pts;
const txStart = pts[0][1];
const txEnd = pts[pts.length - 1][1];

// 2) 等分位移抽帧（关掉过渡，逐档 setTranslate + effect 重算）
const STEPS = 10;
out.frames = [];
for (let i = 0; i <= STEPS; i += 1) {
  const v = txStart + ((txEnd - txStart) * i) / STEPS;
  await page.evaluate((x) => {
    const sw = document.querySelector(".swiper").swiper;
    sw.setTransition(0);
    sw.setTranslate(x);
  }, v);
  await page.waitForTimeout(50);
  const p = `D:/data/autosocial/Easel/motion/_captures/_trial/frames/f${String(i).padStart(2, "0")}.png`;
  out.frames.push({ i, tx: Math.round(v * 100) / 100, path: await page.screenshot({ path: p }) });
}

await page.evaluate(() => { document.querySelector(".swiper").swiper.slideTo(0, 0); });

// 3) 缓动拟合：把归一化进度对归一化时间做比较
const fit = [];
if (pts.length > 3) {
  const tStart = pts[0][0];
  const tEnd = pts[pts.length - 1][0];
  const span = tEnd - tStart || 1;
  for (const [t, x] of pts) {
    const nt = (t - tStart) / span;
    const nx = (x - txStart) / (txEnd - txStart || 1);
    if (nt >= 0 && nt <= 1) fit.push([Math.round(nt * 100) / 100, Math.round(nx * 1000) / 1000]);
  }
}

console.log(JSON.stringify({ curve: { speed: out.curve.speed, cssTransition: out.curve.cssTransition, txStart, txEnd, n: pts.length, head: pts.slice(0, 10), tail: pts.slice(-4) }, fit, frames: out.frames.length }, null, 2));
