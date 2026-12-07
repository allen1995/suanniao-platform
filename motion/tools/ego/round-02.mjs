// round-02.mjs — 抽动效：量真实时间轴（rAF 采样 translate）+ 按 translate 等分抽帧
const task = await taskSpace("motion-capture-card-theater");
const page = task.page("p1");
const out = {};

await page.cdp("Emulation.setDeviceMetricsOverride", {
  width: 1920,
  height: 1080,
  deviceScaleFactor: 1,
  mobile: false,
});

// 1) 读参数（Swiper 实例挂在 window 上吗？取不到就从 DOM 找）
out.params = await page.evaluate(() => {
  const el = document.querySelector(".swiper");
  const sw = el && el.swiper;
  if (!sw) return { swiperInstance: false };
  return {
    swiperInstance: true,
    speed: sw.params.speed,
    effect: sw.params.effect,
    coverflowEffect: sw.params.coverflowEffect,
    slidesPerView: sw.params.slidesPerView,
    centeredSlides: sw.params.centeredSlides,
    spaceBetween: sw.params.spaceBetween,
    slideSize: sw.size,
    translate: sw.translate,
    slideWidth: sw.slides[0] ? sw.slides[0].swiperSlideSize : null,
    snapGrid: sw.snapGrid.slice(0, 8),
  };
});

// 2) 真实时间轴：rAF 采样 translate，采样后复位
out.timeline = await page.evaluate(async () => {
  const el = document.querySelector(".swiper");
  const sw = el.swiper;
  sw.slideTo(0, 0);
  await new Promise((r) => requestAnimationFrame(() => r()));
  const samples = [];
  const t0 = performance.now();
  let stop = false;
  const tick = () => {
    samples.push([Math.round(performance.now() - t0), Math.round(sw.translate * 100) / 100]);
    if (!stop) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
  sw.slideNext(600);
  await new Promise((r) => setTimeout(r, 850));
  stop = true;
  return { from: samples[0], to: samples[samples.length - 1], count: samples.length, samples };
});

// 3) 等分 translate 抽帧（coverflow 的 3D 姿态是 translate 的纯函数，可精确复现）
const from = out.timeline.from[1];
const to = out.timeline.to[1];
const STEPS = 10;
out.frames = [];
for (let i = 0; i <= STEPS; i += 1) {
  const v = from + ((to - from) * i) / STEPS;
  await page.evaluate((x) => {
    const sw = document.querySelector(".swiper").swiper;
    sw.setTransition(0);
    sw.setTranslate(x);
  }, v);
  await page.waitForTimeout(60);
  const p = `D:/data/autosocial/Easel/motion/_captures/_trial/frames/f${String(i).padStart(2, "0")}.png`;
  out.frames.push({ i, translate: Math.round(v * 100) / 100, path: await page.screenshot({ path: p }) });
}

// 4) 复位
await page.evaluate(() => {
  document.querySelector(".swiper").swiper.slideTo(0, 0);
});

console.log(JSON.stringify({ params: out.params, timeline: { from: out.timeline.from, to: out.timeline.to, count: out.timeline.count, first12: out.timeline.samples.slice(0, 12) }, frames: out.frames.length }, null, 2));
console.log("SAMPLES_JSON=" + JSON.stringify(out.timeline.samples));
