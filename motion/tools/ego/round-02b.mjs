// round-02b.mjs — 探 rAF 是否在跑（窗口是否被节流）
const task = await taskSpace("motion-capture-card-theater");
const page = task.page("p1");
const r = await page.evaluate(() => {
  return new Promise((resolve) => {
    let n = 0;
    const t0 = performance.now();
    const tick = () => {
      n += 1;
      if (performance.now() - t0 < 400) requestAnimationFrame(tick);
      else resolve({ rafCount: n, visibility: document.visibilityState, hidden: document.hidden, now: Math.round(performance.now() - t0) });
    };
    requestAnimationFrame(tick);
    setTimeout(() => resolve({ rafCount: n, timeout: true, visibility: document.visibilityState }), 1200);
  });
});
console.log(JSON.stringify(r, null, 2));
