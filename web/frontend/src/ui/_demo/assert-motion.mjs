/* ============================================================================
 * assert-motion.mjs · motion.ts / useTilt.ts 的可执行断言
 *
 * 运行方式（不需要 Playwright / 无头 Chromium）：
 *   1) 先起 dev server：  cd web/frontend && npx vite --port 5199 --strictPort
 *   2) 再跑断言：         ego-browser nodejs < src/ui/_demo/assert-motion.mjs
 *
 * 原理：
 *   - 验证页 _demo/index.html 在 head 里补丁了 requestAnimationFrame、
 *     EventTarget.prototype.addEventListener/removeEventListener、
 *     ResizeObserver / MutationObserver，按调用栈把「运行时模块
 *     (src/ui/motion.ts, src/ui/useTilt.ts) 发起的」调用单独计数。
 *   - reduced-motion 用 CDP Emulation.setEmulatedMedia 真实模拟，
 *     不是改 JS 变量，所以走的是浏览器真正的 matchMedia 路径。
 *   - 每个 case 的时序：reset → mount → 等 800ms → 读数 →
 *     unmount → 等 300ms → reset → 等 600ms → 再读数。
 *     第二次读数若不为 0 就是泄漏。
 *
 * 输出：一段带标记的 JSON（===MOTION-ASSERT-BEGIN=== / END）。
 * ========================================================================== */

const BASE_URL = 'http://localhost:5199/src/ui/_demo/index.html';
const WAIT_AFTER_MOUNT = 800;
const WAIT_AFTER_UNMOUNT = 300;
const WAIT_LEAK_WINDOW = 600;

const out = {
  url: BASE_URL,
  ranAt: new Date().toISOString(),
  cases: [],
  tilt: null,
  pass: true,
};

const task = await taskSpace('motion-runtime assertion');
const page = task.page('p1');

async function emulateMotion(mode) {
  await page.cdp('Emulation.setEmulatedMedia', {
    features: [{ name: 'prefers-reduced-motion', value: mode }],
  });
}

async function openDemo(theme) {
  await page.goto(`${BASE_URL}?theme=${theme}&auto=0`, { timeout: 60000 });
  await page.waitForFunction(() => !!(window.__mt && window.__mt.ready), undefined, {
    timeout: 30000,
  });
}

async function runCase(theme, mode) {
  await emulateMotion(mode);
  await openDemo(theme);

  // 挂载
  await page.evaluate(
    ({ theme }) => {
      window.__mt.reset();
      window.__mt.mount({ theme, cards: 6 });
    },
    { theme },
  );
  await page.waitForTimeout(WAIT_AFTER_MOUNT);

  const mounted = await page.evaluate(() => ({
    stats: window.__mt.stats(),
    tiltOn: window.__mt.tiltOn(),
  }));

  // 卸载 + 泄漏窗口
  await page.evaluate(() => window.__mt.unmount());
  await page.waitForTimeout(WAIT_AFTER_UNMOUNT);
  await page.evaluate(() => window.__mt.reset());
  await page.waitForTimeout(WAIT_LEAK_WINDOW);

  const afterUnmount = await page.evaluate(() => window.__mt.stats());

  const expectReduce = mode === 'reduce';
  const checks = {
    // reduce 下：一帧都不排、一个 DOM 监听都不挂、一个观察者都不建
    rafZeroUnderReduce: expectReduce ? mounted.stats.raf.fromHooks === 0 : true,
    listenersZeroUnderReduce: expectReduce ? mounted.stats.listeners.hooksLive === 0 : true,
    observersZeroUnderReduce: expectReduce ? mounted.stats.observers.fromHooks === 0 : true,
    // 非 reduce 下：确实动了
    rafActiveWhenAllowed: expectReduce ? true : mounted.stats.raf.fromHooks > 0,
    listenersActiveWhenAllowed: expectReduce ? true : mounted.stats.listeners.hooksLive > 0,
    // 卸载后归零
    rafCleanAfterUnmount: afterUnmount.raf.fromHooks === 0,
    listenersCleanAfterUnmount: afterUnmount.listeners.hooksLive === 0,
    observersCleanAfterUnmount: afterUnmount.observers.live === 0,
  };

  const failed = Object.entries(checks)
    .filter(([, ok]) => !ok)
    .map(([name]) => name);
  if (failed.length) out.pass = false;

  out.cases.push({
    theme,
    mode,
    reportedReducedMotion: mounted.stats.reducedMotion,
    mounted: {
      raf: mounted.stats.raf,
      listenersHooksLive: mounted.stats.listeners.hooksLive,
      listenersHooksAdded: mounted.stats.listeners.hooksAdded,
      observersFromHooks: mounted.stats.observers.fromHooks,
      tiltOn: mounted.tiltOn,
    },
    afterUnmount: {
      raf: afterUnmount.raf,
      listenersHooksLive: afterUnmount.listeners.hooksLive,
      observersLive: afterUnmount.observers.live,
    },
    checks,
    failed,
  });
}

async function runTiltCases() {
  await emulateMotion('no-preference');
  await openDemo('02');

  const measure = async (cards) => {
    await page.evaluate((n) => window.__mt.mount({ theme: '02', cards: n }), cards);
    await page.waitForTimeout(220);
    return page.evaluate(() => ({
      cards: document.querySelectorAll('.glass-card').length,
      tiltOn: window.__mt.tiltOn(),
      tiltOff: window.__mt.tiltOff(),
      registered: window.__mt.tiltRegistered(),
    }));
  };

  const at24 = await measure(24);
  const at25 = await measure(25);
  const back24 = await measure(24);

  const checks = {
    // 24 张：全开
    tiltOnAt24: at24.tiltOn === 24,
    // 25 张：超过阈值，一张都不许倾斜
    tiltOffAt25: at25.tiltOn === 0 && at25.tiltOff === 25,
    // 回落到 24：自动恢复
    tiltRecoversAt24: back24.tiltOn === 24,
  };
  const failed = Object.entries(checks)
    .filter(([, ok]) => !ok)
    .map(([name]) => name);
  if (failed.length) out.pass = false;

  out.tilt = { at24, at25, back24, checks, failed };

  await page.evaluate(() => window.__mt.unmount());
}

try {
  await runCase('02', 'no-preference');
  await runCase('02', 'reduce');
  await runCase('01', 'no-preference');
  await runCase('01', 'reduce');
  await runCase('03', 'reduce');
  await runTiltCases();
} catch (error) {
  out.pass = false;
  out.error = String((error && error.stack) || error);
}

console.log('===MOTION-ASSERT-BEGIN===');
console.log(JSON.stringify(out, null, 2));
console.log('===MOTION-ASSERT-END===');

await task.finish({ keep: [] });
