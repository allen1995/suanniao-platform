// round-01.mjs — 试点：打开 card-theater/coverflow-classic.html，确认渲染与依赖可用
const task = await taskSpace("motion-capture-card-theater");
const page = task.page("p1");
const log = {};

await page.cdp("Emulation.setDeviceMetricsOverride", {
  width: 1920,
  height: 1080,
  deviceScaleFactor: 1,
  mobile: false,
});

await page.goto(
  "file:///D:/data/autosocial/Easel/motion/_source/raw/card-theater/coverflow-classic.html",
  { timeout: 45000 },
);
await page.waitForLoadState("load");
await page.waitForTimeout(2500);

log.info = await page.evaluate(() => {
  const slides = document.querySelectorAll(".swiper-slide");
  const first = slides[3] || slides[0];
  return {
    title: document.title,
    swiperLoaded: typeof window.Swiper === "function",
    slideCount: slides.length,
    docSize: [document.documentElement.clientWidth, document.documentElement.clientHeight],
    tailwindApplied: getComputedStyle(document.body).fontFamily,
    sampleSlideTransform: first ? getComputedStyle(first).transform : null,
    slideClasses: first ? first.className : null,
    sidebarOpacity: document.getElementById("info-panel")
      ? getComputedStyle(document.getElementById("info-panel")).opacity
      : null,
    bgColor: getComputedStyle(document.body).backgroundColor,
  };
});

log.shot = await page.screenshot({
  path: "D:/data/autosocial/Easel/motion/_captures/_trial/01-initial.png",
});

console.log(JSON.stringify(log, null, 2));
