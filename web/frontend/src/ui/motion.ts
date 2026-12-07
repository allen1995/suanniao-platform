/* ============================================================================
 * 蒜鸟 · React FX 运行时
 *
 * 移植自 docs/stitch-design/v3/fx/fx.js（400 行，纯 JS + DOM 驱动）。
 * 原版靠 <html data-fx="01|02|03"> + data-fx-* 属性一次性 boot；
 * 这里拆成按元素挂载的 hooks，视觉参数改读 tokens.css 的 --sn-fx-* 变量。
 *
 * 三条硬约束（团队验收标准）：
 *   1. prefers-reduced-motion: reduce 时 —— 不启动 rAF、不挂 DOM 监听，
 *      视觉降级为「直接画一帧静态结果」。
 *   2. 卸载时完整清理：cancelAnimationFrame / removeEventListener /
 *      ResizeObserver.disconnect / MutationObserver.disconnect，并还原内联样式与 class。
 *   3. 颜色一律走 CSS 变量，缺失时按 --sn-primary / --sn-secondary / --sn-tertiary
 *      / --sn-primary-container 兜底（01/03 主题不定义 --sn-fx-c1..c4）。
 *
 * 动效用原生 rAF 而非 gsap：与 fx.js 逐帧算法 1:1，便于对照回归；
 * gsap 留给业务组件自己去用，这里不引入额外 ticker。
 * ========================================================================== */

import { useEffect, useSyncExternalStore } from 'react';
import type { RefObject } from 'react';
import './motion.css';

/* ==========================================================================
 * 0. 基础工具
 * ========================================================================== */

type RGB = [number, number, number];

const HEX3 = /^#([0-9a-f]{3})$/i;
const HEX6 = /^#([0-9a-f]{6})$/i;

/** 解析 #rgb / #rrggbb / rgb() / rgba()。解析不了返回 null，交由上层兜底。 */
export function parseColor(value: string | null | undefined): RGB | null {
  if (!value) return null;
  const s = value.trim();
  if (!s) return null;

  const h6 = HEX6.exec(s);
  if (h6) {
    const n = parseInt(h6[1], 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  }
  const h3 = HEX3.exec(s);
  if (h3) {
    const x = h3[1];
    return [
      parseInt(x[0] + x[0], 16),
      parseInt(x[1] + x[1], 16),
      parseInt(x[2] + x[2], 16),
    ];
  }
  const m = /^rgba?\(\s*([\d.]+)\s*[, ]\s*([\d.]+)\s*[, ]\s*([\d.]+)/i.exec(s);
  if (m) {
    return [
      Math.round(parseFloat(m[1])),
      Math.round(parseFloat(m[2])),
      Math.round(parseFloat(m[3])),
    ];
  }
  return null;
}

/** 统一成 6 位 hex，供 `hex + '45'` 之类的原型写法继续使用。 */
function toHex(value: string, fallback: string): string {
  const rgb = parseColor(value) ?? parseColor(fallback) ?? [0, 0, 0];
  return (
    '#' +
    rgb.map((n) => Math.max(0, Math.min(255, n)).toString(16).padStart(2, '0')).join('')
  );
}

function rgba(hex: string, alpha: number): string {
  const rgb = parseColor(hex) ?? [0, 0, 0];
  return `rgba(${rgb[0]},${rgb[1]},${rgb[2]},${alpha})`;
}

/** 从元素（或 :root）上的计算样式读一个自定义属性。 */
function readVar(style: CSSStyleDeclaration | null, name: string): string {
  if (!style) return '';
  return style.getPropertyValue(name).trim();
}

/** 依次尝试候选值，取第一个能解析成颜色的。 */
function firstColor(style: CSSStyleDeclaration | null, names: string[], fallback: string): string {
  for (const name of names) {
    const raw = readVar(style, name);
    if (raw && parseColor(raw)) return toHex(raw, fallback);
  }
  return toHex('', fallback);
}

export interface FxPalette {
  /** 画布底色 --sn-fx-bg */
  bg: string;
  /** 单色主题光源色 --sn-fx-accent */
  accent: string;
  /** 极光四色 --sn-fx-c1..c4（01/03 用 primary/secondary/tertiary 兜底） */
  cols: [string, string, string, string];
}

const DEFAULT_COLS: [string, string, string, string] = [
  '#6d28d9',
  '#ff4d8d',
  '#38bdf8',
  '#4f46e5',
];

/**
 * 读取当前主题的 FX 调色板。
 * 传入元素则读该元素的计算样式（可局部覆盖），否则读 documentElement。
 */
export function readFxPalette(el?: Element | null): FxPalette {
  if (typeof window === 'undefined' || typeof getComputedStyle !== 'function') {
    return { bg: '#0f0c29', accent: '#caf300', cols: [...DEFAULT_COLS] };
  }
  const target = el ?? document.documentElement;
  const cs = getComputedStyle(target);

  return {
    bg: firstColor(cs, ['--sn-fx-bg'], '#0f0c29'),
    accent: firstColor(cs, ['--sn-fx-accent', '--sn-primary-container'], '#caf300'),
    cols: [
      firstColor(cs, ['--sn-fx-c1', '--sn-primary'], DEFAULT_COLS[0]),
      firstColor(cs, ['--sn-fx-c2', '--sn-secondary'], DEFAULT_COLS[1]),
      firstColor(cs, ['--sn-fx-c3', '--sn-tertiary'], DEFAULT_COLS[2]),
      firstColor(cs, ['--sn-fx-c4', '--sn-primary-container'], DEFAULT_COLS[3]),
    ],
  };
}

/* ==========================================================================
 * 1. prefers-reduced-motion
 *
 * 单例 + useSyncExternalStore：
 *   - reduce 生效时：不订阅媒体查询、不挂任何监听（满足「一个监听都不挂」）
 *   - 仅在「当前未开启 reduce」时才监听 change，这样用户中途打开
 *     「减弱动效」能立刻降级；反向（reduce → 开动效）需要刷新页面。
 * ========================================================================== */

const REDUCE_QUERY = '(prefers-reduced-motion: reduce)';

let reduceMql: MediaQueryList | null = null;
let reduceSnapshot = false;
let reduceBound = false;
const reduceSubs = new Set<() => void>();

function ensureReduceQuery(): MediaQueryList | null {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return null;
  if (!reduceMql) {
    reduceMql = window.matchMedia(REDUCE_QUERY);
    reduceSnapshot = reduceMql.matches;
  }
  return reduceMql;
}

function notifyReduceSubs(): void {
  for (const fn of Array.from(reduceSubs)) fn();
}

function onReduceChange(event: MediaQueryListEvent): void {
  reduceSnapshot = event.matches;
  notifyReduceSubs();
}

function subscribeReduce(cb: () => void): () => void {
  const mql = ensureReduceQuery();
  if (!mql) return () => {};
  reduceSubs.add(cb);
  if (!reduceBound && !reduceSnapshot) {
    mql.addEventListener('change', onReduceChange);
    reduceBound = true;
  }
  return () => {
    reduceSubs.delete(cb);
    // 媒体查询监听是模块级单例，只有一个，交给页面生命周期回收
  };
}

function getReduceSnapshot(): boolean {
  ensureReduceQuery();
  return reduceSnapshot;
}

function getReduceServerSnapshot(): boolean {
  return false;
}

/** 是否应禁用动效。reduce 生效时所有 hook 都会退化成静态画面。 */
export function useReducedMotion(): boolean {
  return useSyncExternalStore(subscribeReduce, getReduceSnapshot, getReduceServerSnapshot);
}

/* ==========================================================================
 * 2. 极光流体画布（02）
 * ========================================================================== */

export interface AuroraOptions {
  /** 相位步进，原型 0.007 */
  speed?: number;
  /** 是否跟随指针（原型跟随） */
  pointerFollow?: boolean;
  /** devicePixelRatio 上限，原型 2 */
  maxDpr?: number;
  /** 覆盖调色板（不传则读 CSS 变量） */
  palette?: FxPalette;
}

interface PointerState {
  x: number;
  y: number;
  moved: boolean;
}

/**
 * 极光 Canvas。
 * 颜色：--sn-fx-bg / --sn-fx-c1..c4（缺失时 --sn-primary 等兜底）。
 * 主题切换（data-theme / data-colorway 变化）会重新取色。
 */
export function useAurora(
  canvasRef: RefObject<HTMLCanvasElement | null>,
  options: AuroraOptions = {},
): void {
  const reduced = useReducedMotion();

  useEffect(() => {
    const mounted = canvasRef.current;
    if (!mounted) return;
    const got = mounted.getContext('2d');
    if (!got) return;
    // 重新绑定成非空 const：函数声明里 TS 会丢失收窄信息
    const canvas: HTMLCanvasElement = mounted;
    const ctx: CanvasRenderingContext2D = got;

    const maxDpr = options.maxDpr ?? 2;
    const speed = options.speed ?? 0.007;
    const follow = options.pointerFollow !== false;

    let palette: FxPalette = options.palette ?? readFxPalette(canvas);
    let width = 0;
    let height = 0;
    let phase = 0;
    let raf = 0;
    let alive = true;

    const pointer: PointerState = {
      x: window.innerWidth / 2,
      y: window.innerHeight / 2,
      moved: false,
    };
    let mx = pointer.x;
    let my = window.innerHeight * 0.42;

    function resize(): void {
      const dpr = Math.min(window.devicePixelRatio || 1, maxDpr);
      width = canvas.clientWidth || window.innerWidth;
      height = canvas.clientHeight || window.innerHeight;
      canvas.width = Math.max(1, Math.floor(width * dpr));
      canvas.height = Math.max(1, Math.floor(height * dpr));
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    function draw(): void {
      if (!width || !height) return;
      const w = width;
      const h = height;
      ctx.clearRect(0, 0, w, h);
      ctx.globalCompositeOperation = 'lighter';

      const R = Math.max(w, h);
      const orbs = [
        { x: w * (0.25 + 0.18 * Math.sin(phase)), y: h * (0.3 + 0.16 * Math.cos(phase * 0.8)), r: R * 0.42, c: palette.cols[0] },
        { x: w * (0.75 + 0.16 * Math.cos(phase * 0.9)), y: h * (0.28 + 0.18 * Math.sin(phase * 1.1)), r: R * 0.38, c: palette.cols[1] },
        { x: w * (0.55 + 0.2 * Math.sin(phase * 0.7 + 2)), y: h * (0.75 + 0.14 * Math.cos(phase)), r: R * 0.44, c: palette.cols[2] },
        { x: w * (0.2 + 0.15 * Math.cos(phase * 1.2)), y: h * (0.78 + 0.12 * Math.sin(phase * 0.9)), r: R * 0.36, c: palette.cols[3] },
      ];

      for (const o of orbs) {
        const g = ctx.createRadialGradient(o.x, o.y, 0, o.x, o.y, o.r);
        g.addColorStop(0, rgba(o.c, 0x45 / 255));
        g.addColorStop(0.5, rgba(o.c, 0x15 / 255));
        g.addColorStop(1, 'rgba(0,0,0,0)');
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(o.x, o.y, o.r, 0, Math.PI * 2);
        ctx.fill();
      }

      // 跟随指针的柔光晕
      mx += (pointer.x - mx) * 0.1;
      my += (pointer.y - my) * 0.1;
      const mg = ctx.createRadialGradient(mx, my, 0, mx, my, 270);
      mg.addColorStop(0, rgba(palette.cols[2], 0x3d / 255));
      mg.addColorStop(0.55, rgba(palette.cols[1], 0x14 / 255));
      mg.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.fillStyle = mg;
      ctx.beginPath();
      ctx.arc(mx, my, 270, 0, Math.PI * 2);
      ctx.fill();

      ctx.globalCompositeOperation = 'source-over';
    }

    resize();

    if (reduced) {
      // 静态降级：只画一帧，不开 rAF、不挂监听、不建观察者
      draw();
      return () => {
        alive = false;
        ctx.clearRect(0, 0, width, height);
      };
    }

    const onPointerMove = (event: PointerEvent): void => {
      pointer.x = event.clientX;
      pointer.y = event.clientY;
      pointer.moved = true;
    };

    function loop(): void {
      if (!alive) return;
      phase += speed;
      draw();
      raf = window.requestAnimationFrame(loop);
    }

    const onResize = (): void => {
      resize();
      draw();
    };

    const resizeObserver = new ResizeObserver(onResize);
    resizeObserver.observe(canvas);

    // 主题色变化时重新取色
    const themeObserver = new MutationObserver(() => {
      palette = options.palette ?? readFxPalette(canvas);
      draw();
    });
    themeObserver.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['data-theme', 'data-colorway', 'data-fx', 'class', 'style'],
    });

    if (follow) window.addEventListener('pointermove', onPointerMove, { passive: true });

    raf = window.requestAnimationFrame(loop);

    return () => {
      alive = false;
      window.cancelAnimationFrame(raf);
      if (follow) window.removeEventListener('pointermove', onPointerMove);
      resizeObserver.disconnect();
      themeObserver.disconnect();
      ctx.clearRect(0, 0, width, height);
    };
  }, [reduced, canvasRef, options.maxDpr, options.speed, options.pointerFollow, options.palette]);
}

/* ==========================================================================
 * 3. 矢量场准星画布（01）
 * ========================================================================== */

interface FieldNode {
  x: number;
  y: number;
  angle: number;
  glow: number;
}

export interface VectorFieldOptions {
  /** 网格间距，原型：<640px 用 48，否则 54 */
  spacing?: number;
  /** 指针影响半径，原型 210 */
  radius?: number;
  maxDpr?: number;
  palette?: FxPalette;
}

/** 01 酸性金属的矢量场准星背景。颜色取 --sn-fx-accent（缺失时 --sn-primary-container）。 */
export function useVectorField(
  canvasRef: RefObject<HTMLCanvasElement | null>,
  options: VectorFieldOptions = {},
): void {
  const reduced = useReducedMotion();

  useEffect(() => {
    const mounted = canvasRef.current;
    if (!mounted) return;
    const got = mounted.getContext('2d');
    if (!got) return;
    const canvas: HTMLCanvasElement = mounted;
    const ctx: CanvasRenderingContext2D = got;

    const maxDpr = options.maxDpr ?? 2;
    const radius = options.radius ?? 210;
    const spacingOpt = options.spacing;

    let palette: FxPalette = options.palette ?? readFxPalette(canvas);
    let width = 0;
    let height = 0;
    let nodes: FieldNode[] = [];
    let raf = 0;
    let alive = true;

    const pointer: PointerState = {
      x: window.innerWidth / 2,
      y: window.innerHeight / 2,
      moved: false,
    };

    function resize(): void {
      const dpr = Math.min(window.devicePixelRatio || 1, maxDpr);
      width = canvas.clientWidth || window.innerWidth;
      height = canvas.clientHeight || window.innerHeight;
      canvas.width = Math.max(1, Math.floor(width * dpr));
      canvas.height = Math.max(1, Math.floor(height * dpr));
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    function buildNodes(): void {
      const spacing = spacingOpt ?? (width < 640 ? 48 : 54);
      nodes = [];
      for (let y = spacing / 2; y < height; y += spacing) {
        for (let x = spacing / 2; x < width; x += spacing) {
          nodes.push({ x, y, angle: 0, glow: 0 });
        }
      }
    }

    function draw(): void {
      if (!width || !height) return;
      const accent = parseColor(palette.accent) ?? [202, 243, 0];
      const [ar, ag, ab] = accent;

      ctx.clearRect(0, 0, width, height);

      // 光标处的酸性光池
      if (pointer.moved) {
        const pg = ctx.createRadialGradient(pointer.x, pointer.y, 0, pointer.x, pointer.y, 280);
        pg.addColorStop(0, `rgba(${ar},${ag},${ab},0.15)`);
        pg.addColorStop(0.45, `rgba(${ar},${ag},${ab},0.05)`);
        pg.addColorStop(1, 'rgba(0,0,0,0)');
        ctx.fillStyle = pg;
        ctx.beginPath();
        ctx.arc(pointer.x, pointer.y, 280, 0, Math.PI * 2);
        ctx.fill();
      }

      const radiusSq = radius * radius;
      for (const n of nodes) {
        const dx = pointer.x - n.x;
        const dy = pointer.y - n.y;
        const d2 = dx * dx + dy * dy;
        if (d2 < radiusSq) {
          const target = Math.atan2(dy, dx);
          let diff = target - n.angle;
          while (diff > Math.PI) diff -= Math.PI * 2;
          while (diff < -Math.PI) diff += Math.PI * 2;
          n.angle += diff * 0.38;
          n.glow += (1 - Math.sqrt(d2) / radius - n.glow) * 0.35;
        } else {
          n.angle += (0 - n.angle) * 0.14;
          n.glow += (0 - n.glow) * 0.14;
        }

        ctx.save();
        ctx.translate(n.x, n.y);
        ctx.rotate(n.angle);
        if (n.glow > 0.04) {
          ctx.strokeStyle = `rgba(${ar},${ag},${ab},${0.3 + n.glow * 0.7})`;
          ctx.lineWidth = 1 + n.glow * 1.1;
          const len = 6 + n.glow * 7;
          ctx.beginPath();
          ctx.moveTo(-len, 0);
          ctx.lineTo(len, 0);
          ctx.moveTo(0, -4);
          ctx.lineTo(0, 4);
          ctx.stroke();
        } else {
          ctx.strokeStyle = 'rgba(255,255,255,0.11)';
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.moveTo(-4, 0);
          ctx.lineTo(4, 0);
          ctx.moveTo(0, -4);
          ctx.lineTo(0, 4);
          ctx.stroke();
        }
        ctx.restore();
      }
    }

    resize();
    buildNodes();

    if (reduced) {
      // 静态降级：指针归位到中心，只画一帧
      pointer.x = width / 2;
      pointer.y = height / 2;
      draw();
      return () => {
        alive = false;
        ctx.clearRect(0, 0, width, height);
      };
    }

    const onPointerMove = (event: PointerEvent): void => {
      pointer.x = event.clientX;
      pointer.y = event.clientY;
      pointer.moved = true;
    };

    function loop(): void {
      if (!alive) return;
      draw();
      raf = window.requestAnimationFrame(loop);
    }

    const resizeObserver = new ResizeObserver(() => {
      resize();
      buildNodes();
      draw();
    });
    resizeObserver.observe(canvas);

    window.addEventListener('pointermove', onPointerMove, { passive: true });
    raf = window.requestAnimationFrame(loop);

    return () => {
      alive = false;
      window.cancelAnimationFrame(raf);
      window.removeEventListener('pointermove', onPointerMove);
      resizeObserver.disconnect();
      nodes = [];
      ctx.clearRect(0, 0, width, height);
    };
  }, [reduced, canvasRef, options.maxDpr, options.radius, options.spacing, options.palette]);
}

/* ==========================================================================
 * 4. 聚光灯卡片（02）
 * ========================================================================== */

/**
 * 聚光灯卡片：鼠标位置实时点亮表面泛光 + 1px 发光描边。
 * 原型是 document 级 pointermove 广播到所有卡片；这里每个卡片挂自己的
 * pointermove，作用域更小、卸载时精确回收。
 */
export function useSpotlight(ref: RefObject<HTMLElement | null>): void {
  const reduced = useReducedMotion();

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.classList.add('fx-spot');

    if (reduced) {
      return () => {
        el.classList.remove('fx-spot');
      };
    }

    const onMove = (event: PointerEvent): void => {
      const rect = el.getBoundingClientRect();
      el.style.setProperty('--sx', `${event.clientX - rect.left}px`);
      el.style.setProperty('--sy', `${event.clientY - rect.top}px`);
    };
    const onLeave = (): void => {
      el.style.setProperty('--sx', '-600px');
      el.style.setProperty('--sy', '-600px');
    };

    el.addEventListener('pointermove', onMove, { passive: true });
    el.addEventListener('pointerleave', onLeave);

    return () => {
      el.removeEventListener('pointermove', onMove);
      el.removeEventListener('pointerleave', onLeave);
      el.classList.remove('fx-spot');
      el.style.removeProperty('--sx');
      el.style.removeProperty('--sy');
    };
  }, [reduced, ref]);
}

/* ==========================================================================
 * 5. 玻璃按钮流光（02）
 * ========================================================================== */

/** 玻璃按钮流光：悬停时按钮表面跟随指针亮起。 */
export function useGlassGlow(ref: RefObject<HTMLElement | null>): void {
  const reduced = useReducedMotion();

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.classList.add('fx-glow');

    if (reduced) {
      return () => {
        el.classList.remove('fx-glow');
      };
    }

    const onMove = (event: PointerEvent): void => {
      const rect = el.getBoundingClientRect();
      el.style.setProperty('--bx', `${event.clientX - rect.left}px`);
      el.style.setProperty('--by', `${event.clientY - rect.top}px`);
    };

    el.addEventListener('pointermove', onMove, { passive: true });

    return () => {
      el.removeEventListener('pointermove', onMove);
      el.classList.remove('fx-glow');
      el.style.removeProperty('--bx');
      el.style.removeProperty('--by');
    };
  }, [reduced, ref]);
}

/* ==========================================================================
 * 6. 折光棱镜球（02）
 * ========================================================================== */

export interface PrismOptions {
  /** 跟随灵敏度，原型 0.03 */
  strength?: number;
}

/**
 * 折光棱镜球：指针移动时旋转 conic-gradient 并轻微位移。
 * 原型挂在 orb.closest('section, div') 上；这里默认用父元素作为宿主，
 * 也可用 options.hostRef 显式指定。
 */
export function usePrism(
  ref: RefObject<HTMLElement | null>,
  options: PrismOptions & { hostRef?: RefObject<HTMLElement | null> } = {},
): void {
  const reduced = useReducedMotion();

  useEffect(() => {
    const orb = ref.current;
    if (!orb) return;
    const host = options.hostRef?.current ?? orb.parentElement;
    if (!host) return;

    const strength = options.strength ?? 0.03;

    if (reduced) {
      // 静态降级：固定一个好看的折射角，不位移
      orb.style.setProperty('--orb-angle', '140deg');
      orb.style.transform = 'translate3d(0,0,0)';
      return () => {
        orb.style.removeProperty('--orb-angle');
        orb.style.removeProperty('transform');
      };
    }

    const onMove = (event: PointerEvent): void => {
      const rect = host.getBoundingClientRect();
      const dx = event.clientX - (rect.left + rect.width / 2);
      const dy = event.clientY - (rect.top + rect.height / 2);
      const angle = (Math.atan2(dy, dx) * 180) / Math.PI + 180;
      orb.style.setProperty('--orb-angle', `${angle.toFixed(1)}deg`);
      orb.style.transform = `translate3d(${(dx * strength).toFixed(1)}px, ${(dy * strength).toFixed(1)}px, 0)`;
    };
    const onLeave = (): void => {
      orb.style.transform = 'translate3d(0,0,0)';
    };

    host.addEventListener('pointermove', onMove, { passive: true });
    host.addEventListener('pointerleave', onLeave);

    return () => {
      host.removeEventListener('pointermove', onMove);
      host.removeEventListener('pointerleave', onLeave);
      orb.style.removeProperty('--orb-angle');
      orb.style.removeProperty('transform');
    };
  }, [reduced, ref, options.hostRef, options.strength]);
}

/* ==========================================================================
 * 7. 宣纸颗粒（03）
 * ========================================================================== */

/** 宣纸纤维颗粒叠加层。纯 CSS 背景，无 rAF、无监听，reduce 下同样保留。 */
export function useGrain(ref: RefObject<HTMLElement | null>): void {
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.classList.add('fx-grain');
    return () => {
      el.classList.remove('fx-grain');
    };
  }, [ref]);
}

/* ==========================================================================
 * 8. 字符分裂（01）
 * ========================================================================== */

/** 把文本节点拆成 .fx-char 的 span 列表（保持空白节点原样）。 */
function splitCharsIn(root: HTMLElement): void {
  if (root.dataset.fxSplit === '1') return;
  root.dataset.fxSplit = '1';

  const walk = (node: Node): void => {
    const kids = Array.from(node.childNodes);
    for (const child of kids) {
      if (child.nodeType === Node.TEXT_NODE) {
        const text = child.nodeValue ?? '';
        const frag = document.createDocumentFragment();
        for (const ch of text) {
          if (/\s/.test(ch)) {
            frag.appendChild(document.createTextNode(ch));
          } else {
            const span = document.createElement('span');
            span.className = 'fx-char';
            span.textContent = ch;
            frag.appendChild(span);
          }
        }
        node.replaceChild(frag, child);
      } else if (child.nodeType === Node.ELEMENT_NODE) {
        const element = child as HTMLElement;
        if (!element.classList.contains('fx-char')) walk(element);
      }
    }
  };

  walk(root);
}

/**
 * 字符级 RGB 色散：把元素文本拆成单字符 span，hover 时由 CSS 做位移与色散。
 * 卸载时还原原始 HTML，避免留下成百上千个 span。
 */
export function useChars(ref: RefObject<HTMLElement | null>): void {
  useEffect(() => {
    const el = ref.current;
    if (!el) return;

    const original = el.innerHTML;
    splitCharsIn(el);

    return () => {
      el.innerHTML = original;
      delete el.dataset.fxSplit;
    };
  }, [ref]);
}

/* ==========================================================================
 * 9. 磁吸按钮（01）
 * ========================================================================== */

export interface MagnetOptions {
  /** 位移系数，原型 0.2 */
  strength?: number;
}

/** 磁吸按钮：指针靠近时按钮朝指针方向位移。 */
export function useMagnets(
  ref: RefObject<HTMLElement | null>,
  options: MagnetOptions = {},
): void {
  const reduced = useReducedMotion();

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.classList.add('fx-magnet');

    if (reduced) {
      return () => {
        el.classList.remove('fx-magnet');
      };
    }

    const strength = options.strength ?? 0.2;

    const onMove = (event: PointerEvent): void => {
      const rect = el.getBoundingClientRect();
      const dx = (event.clientX - rect.left - rect.width / 2) * strength;
      const dy = (event.clientY - rect.top - rect.height / 2) * strength;
      el.style.translate = `${dx.toFixed(1)}px ${dy.toFixed(1)}px`;
    };
    const onLeave = (): void => {
      el.style.translate = '0px 0px';
    };

    el.addEventListener('pointermove', onMove, { passive: true });
    el.addEventListener('pointerleave', onLeave);

    return () => {
      el.removeEventListener('pointermove', onMove);
      el.removeEventListener('pointerleave', onLeave);
      el.classList.remove('fx-magnet');
      el.style.removeProperty('translate');
    };
  }, [reduced, ref, options.strength]);
}

/* ==========================================================================
 * 10. 索引行酸性黄高亮（01）
 * ========================================================================== */

/** 索引行自下而上的酸性黄高亮。纯 CSS hover，无监听。 */
export function useAcidRows(ref: RefObject<HTMLElement | null>): void {
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.classList.add('fx-acid-row');
    return () => {
      el.classList.remove('fx-acid-row');
    };
  }, [ref]);
}

/* ==========================================================================
 * 11. clip-path 揭幕（03）
 * ========================================================================== */

export interface RevealOptions {
  /** 该元素的 transition-delay（毫秒）。原型按索引算：min(i*55, 480) */
  delay?: number;
  /** 兜底强制显形时间，原型 1600ms */
  fallback?: number;
}

/** clip-path 遮罩揭幕。reduce 下直接显形，不排 rAF。 */
export function useReveal(
  ref: RefObject<HTMLElement | null>,
  options: RevealOptions = {},
): void {
  const reduced = useReducedMotion();

  useEffect(() => {
    const el = ref.current;
    if (!el) return;

    const delay = options.delay ?? 0;
    el.classList.add('fx-reveal');
    el.style.transitionDelay = `${delay}ms`;

    if (reduced) {
      el.classList.add('fx-in');
      return () => {
        el.classList.remove('fx-reveal', 'fx-in');
        el.style.removeProperty('transition-delay');
      };
    }

    const raf = window.requestAnimationFrame(() => {
      el.classList.add('fx-in');
    });
    // 兜底：无论如何 fallback 之后全部显形
    const timer = window.setTimeout(() => {
      el.classList.add('fx-in');
    }, options.fallback ?? 1600);

    return () => {
      window.cancelAnimationFrame(raf);
      window.clearTimeout(timer);
      el.classList.remove('fx-reveal', 'fx-in');
      el.style.removeProperty('transition-delay');
    };
  }, [reduced, ref, options.delay, options.fallback]);
}

/* ==========================================================================
 * 12. 入场上升（02）
 * ========================================================================== */

export interface RiseOptions {
  /** 每张卡片错开的延迟，原型 70ms */
  step?: number;
  /** 该元素在同组中的序号，乘 step 得到延迟 */
  index?: number;
  /** 动画结束后清理的时间，原型 1500ms */
  cleanup?: number;
}

/** 入场上升。reduce 下完全不加 fx-rise（视觉直接到位）。 */
export function useRise(ref: RefObject<HTMLElement | null>, options: RiseOptions = {}): void {
  const reduced = useReducedMotion();

  useEffect(() => {
    const el = ref.current;
    if (!el || reduced) return;

    const step = options.step ?? 70;
    const index = options.index ?? 0;
    el.classList.add('fx-rise');
    el.style.animationDelay = `${index * step}ms`;

    const timer = window.setTimeout(() => {
      el.classList.remove('fx-rise');
      el.style.opacity = '1';
      el.style.transform = 'none';
    }, options.cleanup ?? 1500);

    return () => {
      window.clearTimeout(timer);
      el.classList.remove('fx-rise');
      el.style.removeProperty('animation-delay');
      el.style.removeProperty('opacity');
      el.style.removeProperty('transform');
    };
  }, [reduced, ref, options.step, options.index, options.cleanup]);
}

/* ==========================================================================
 * 13. 压低页面自带的静态光晕（02）
 * ========================================================================== */

/**
 * 原型里账户页自带 4 个 -z-10 的模糊光球，与动态极光叠加会过曝，降一半透明度。
 * 这里做成 hook：命中条件与原版一致（body > div，fixed + pointer-events:none + z<0）。
 * 无 rAF、无监听，reduce 下同样生效。
 */
export function useDimStaticOrbs(enabled = true): void {
  useEffect(() => {
    if (!enabled || typeof document === 'undefined') return;

    const touched: HTMLElement[] = [];
    Array.from(document.querySelectorAll<HTMLElement>('body > div')).forEach((el) => {
      const cs = getComputedStyle(el);
      const z = parseInt(cs.zIndex, 10);
      if (cs.position === 'fixed' && cs.pointerEvents === 'none' && z < 0) {
        touched.push(el);
        el.style.opacity = '0.45';
      }
    });

    return () => {
      for (const el of touched) el.style.removeProperty('opacity');
    };
  }, [enabled]);
}

/* ==========================================================================
 * 14. 当前 FX 主题
 * ========================================================================== */

/** 读取 <html data-theme|data-fx>，变化时自动更新（MutationObserver，非事件监听）。 */
export function useFxTheme(): '01' | '02' | '03' | null {
  const subscribe = (cb: () => void): (() => void) => {
    const observer = new MutationObserver(cb);
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['data-theme', 'data-fx'],
    });
    return () => observer.disconnect();
  };
  const get = (): string => {
    const root = document.documentElement;
    return root.dataset.theme || root.dataset.fx || '';
  };
  return getThemeFrom(useSyncExternalStore(subscribe, get, () => ''));
}

function getThemeFrom(value: string): '01' | '02' | '03' | null {
  if (value === '01' || value === '02' || value === '03') return value;
  return null;
}
