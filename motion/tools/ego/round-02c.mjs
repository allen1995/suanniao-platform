// round-02c.mjs — 单独采时间轴，带错误兜底
const task = await taskSpace("motion-capture-card-theater");
const page = task.page("p1");
const r = await page.evaluate(() => {
  return new Promise((resolve) => {
    const out = { steps: [] };
    try {
      const el = document.querySelector(".swiper");
      const sw = el && el.swiper;
      out.hasSw = !!sw;
      if (!sw) return resolve(out);
      out.translateType = typeof sw.translate;
      out.speed = sw.params.speed;
      sw.slideTo(0, 0);
      const t0 = performance.now();
      let n = 0;
      const tick = () => {
        n += 1;
        if (n <= 200) out.steps.push([Math.round(performance.now() - t0), Number(sw.translate.toFixed(2))]);
        if (performance.now() - t0 < 900) requestAnimationFrame(tick);
        else resolve(out);
      };
      requestAnimationFrame(tick);
      setTimeout(() => {
        try { sw.slideNext(600); } catch (e) { out.slideErr = String(e); }
      }, 40);
      setTimeout(() => resolve(out), 1600);
    } catch (e) {
      out.err = String(e);
      resolve(out);
    }
  });
});
console.log("COUNT=" + r.steps.length + " hasSw=" + r.hasSw + " speed=" + r.speed + " err=" + (r.err || r.slideErr || "-"));
console.log("HEAD=" + JSON.stringify(r.steps.slice(0, 15)));
console.log("TAIL=" + JSON.stringify(r.steps.slice(-6)));
