// round-02a.mjs — 找 Swiper 实例句柄
const task = await taskSpace("motion-capture-card-theater");
const page = task.page("p1");
const info = await page.evaluate(() => {
  const el = document.querySelector(".swiper");
  const keys = el ? Object.keys(el).slice(0, 20) : [];
  return {
    hasWindowSwiperCtor: typeof window.Swiper,
    windowSwiperVar: typeof window.swiper,
    elKeys: keys,
    elSwiper: el && typeof el.swiper,
    globalish: Object.keys(window).filter((k) => /swiper/i.test(k)),
  };
});
console.log(JSON.stringify(info, null, 2));
