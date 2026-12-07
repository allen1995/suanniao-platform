/* ============================================================================
   验证页入口：把 motion.ts / useTilt.ts 的每一层效果摆成一个可截图的页面，
   并对外暴露 window.__mt，让 assert-motion.mjs 能「重置计数 → 挂载 → 读数 →
   卸载 → 再读数」，从而做出 reduced-motion 与泄漏的断言。

   页面本身不挂任何动效监听（按钮都是 React 的合成事件），
   所以计数器里出现的监听全部来自 /src/ui/motion.ts 与 /src/ui/useTilt.ts。
   ========================================================================== */

import { StrictMode, useRef } from 'react';
import type { ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { flushSync } from 'react-dom';

import {
  useAcidRows,
  useAurora,
  useChars,
  useDimStaticOrbs,
  useGlassGlow,
  useGrain,
  useMagnets,
  usePrism,
  useReducedMotion,
  useReveal,
  useRise,
  useSpotlight,
  useVectorField,
} from '../motion';
import { useTilt } from '../useTilt';

import './demo.css';

type Theme = '01' | '02' | '03';

/* ---------------------------------------------------------------- 图层 ---- */

function AuroraLayer() {
  const ref = useRef<HTMLCanvasElement>(null);
  useAurora(ref);
  return <canvas ref={ref} className="fx-canvas" aria-hidden="true" />;
}

function VectorFieldLayer() {
  const ref = useRef<HTMLCanvasElement>(null);
  useVectorField(ref);
  return <canvas ref={ref} className="fx-canvas" aria-hidden="true" />;
}

function GrainLayer() {
  const ref = useRef<HTMLDivElement>(null);
  useGrain(ref);
  return <div ref={ref} aria-hidden="true" />;
}


/* 原型 02-aurora 在 body 下有一层固定的模糊光球（-z-10），
   与 canvas 极光叠加才得到完整的弥散效果。这里照搬结构以便对照。 */
const STATIC_ORBS = [
  { top: '-8rem', left: '-6rem', size: 520, color: 'var(--sn-fx-c1, #6d28d9)', opacity: 0.35 },
  { top: '25%', right: '-6rem', size: 480, color: 'var(--sn-fx-c2, #ff4d8d)', opacity: 0.3 },
  { bottom: '-8rem', left: '25%', size: 560, color: 'var(--sn-fx-c3, #38bdf8)', opacity: 0.25 },
  { bottom: '25%', right: '33%', size: 420, color: 'var(--sn-fx-c4, #4f46e5)', opacity: 0.3 },
];

function StaticOrbs() {
  return (
    <div className="demo-orbs" aria-hidden="true">
      {STATIC_ORBS.map((orb, i) => (
        <div
          key={i}
          className="demo-orb"
          style={{
            top: orb.top,
            right: orb.right,
            bottom: orb.bottom,
            left: orb.left,
            width: `${orb.size}px`,
            height: `${orb.size}px`,
            opacity: orb.opacity,
            background: `radial-gradient(circle, ${orb.color} 0%, transparent 70%)`,
          }}
        />
      ))}
    </div>
  );
}

function Prism() {
  const hostRef = useRef<HTMLDivElement>(null);
  const orbRef = useRef<HTMLDivElement>(null);
  usePrism(orbRef, { hostRef });
  return (
    <div className="prism-host" ref={hostRef}>
      <div className="prism-sphere" ref={orbRef} />
    </div>
  );
}

/* -------------------------------------------------------------- 卡片 ---- */

interface CardProps {
  index: number;
  depth: number;
  label: string;
  value: string;
  note: string;
}

function FxCard({ index, depth, label, value, note }: CardProps) {
  const ref = useRef<HTMLDivElement>(null);
  // 三组卡片级效果始终挂载，靠 data-theme 的 CSS 决定是否可见，
  // 这样 01/02/03 三个主题的监听/帧数口径一致，便于断言。
  useSpotlight(ref);
  useTilt(ref, { depth });
  useReveal(ref, { delay: Math.min(index * 55, 480) });

  return (
    <div className="glass-card" ref={ref}>
      <p className="glass-card-label">{label}</p>
      <p className="glass-card-value">{value}</p>
      <p className="glass-card-note">{note}</p>
    </div>
  );
}

function GlowButton({ children, ghost = false }: { children: string; ghost?: boolean }) {
  const ref = useRef<HTMLButtonElement>(null);
  useGlassGlow(ref);
  useMagnets(ref);
  return (
    <button type="button" ref={ref} className={ghost ? 'glass-btn glass-btn--ghost' : 'glass-btn'}>
      {children}
    </button>
  );
}

function TopicRow({ no, text }: { no: string; text: string }) {
  const ref = useRef<HTMLDivElement>(null);
  useAcidRows(ref);
  return (
    <div className="topic-card" ref={ref}>
      <span className="no">{no}</span>
      <span>{text}</span>
    </div>
  );
}

function RiseBlock({ index, children }: { index: number; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useRise(ref, { index });
  return <div ref={ref}>{children}</div>;
}

function Title({ theme }: { theme: Theme }) {
  const ref = useRef<HTMLHeadingElement>(null);
  useChars(ref);
  return (
    <h1 className="demo-title" ref={ref}>
      {theme === '01' ? '蒜鸟酸性金属' : theme === '02' ? '蒜鸟弥散光影' : '蒜鸟东方侘寂'}
    </h1>
  );
}

/* -------------------------------------------------------------- 舞台 ---- */

const CARD_COPY: Array<[string, string, string]> = [
  ['本周新增粉丝', '12,480', '环比 +18.4%'],
  ['内容完播率', '38.2%', '高于同类账号 9.1pt'],
  ['待发布任务', '06', '3 条已排期'],
  ['平均互动率', '4.7%', '近 7 日滚动'],
  ['素材库存', '328', '视频 214 / 图文 114'],
  ['选题命中率', '61%', '较上周 -2.3pt'],
];

interface StageProps {
  theme: Theme;
  cards: number;
  depth: number;
}

function Stage({ theme, cards, depth }: StageProps) {
  const reduced = useReducedMotion();
  useDimStaticOrbs(theme === '02');

  return (
    <>
      {theme === '02' ? <AuroraLayer /> : null}
      {theme === '01' ? <VectorFieldLayer /> : null}
      {theme === '03' ? <GrainLayer /> : null}
      {theme === '02' ? <StaticOrbs /> : null}

      <div className="demo-shell">
        <header className="demo-head">
          <div>
            <span className="demo-kicker">motion.ts · React FX runtime</span>
            <Title theme={theme} />
            <p className="demo-sub">
              从 fx.js 移植的极光 / 准星场 / 聚光灯 / 玻璃流光 / 棱镜 / 字符色散 / 磁吸 /
              颗粒 / 揭幕 / 入场，加上新增的卡片 3D 倾斜（同屏 &gt; 24 张自动关闭）。
            </p>
            <div className="hero-actions">
              <GlowButton>开始创作</GlowButton>
              <GlowButton ghost>查看数据</GlowButton>
              <GlowButton ghost>排期日历</GlowButton>
            </div>
          </div>
          <Prism />
        </header>

        <div className={cards > 12 ? 'card-grid card-grid--dense' : 'card-grid'}>
          {Array.from({ length: cards }, (_, i) => {
            const copy = CARD_COPY[i % CARD_COPY.length];
            return (
              <FxCard
                key={`${theme}-${i}`}
                index={i}
                depth={depth}
                label={copy[0]}
                value={copy[1]}
                note={copy[2]}
              />
            );
          })}
        </div>

        <RiseBlock index={0}>
          <div className="topic-list">
            {['AI 剪辑工具实测：从粗剪到成片', '小红书图文封面公式', '一周涨粉 5000 的复盘'].map(
              (text, i) => (
                <TopicRow key={text} no={`0${i + 1}`} text={text} />
              ),
            )}
          </div>
        </RiseBlock>

        <div className="stat-panel">
          {`主题 theme         : ${theme}
reduced-motion     : ${reduced ? 'true（静态降级）' : 'false'}
tilt 阈值          : 24（超过即全部关闭）
tilt 实时状态      : window.__mt.tiltOn() 返回当前 on 数量
hook 监听 / 帧数   : window.__MT.snapshot()`}
        </div>
      </div>
    </>
  );
}

/* ------------------------------------------------------------ 测试出口 ---- */

interface MountOptions {
  theme?: Theme;
  cards?: number;
  depth?: number;
}

interface MotionHarness {
  ready: boolean;
  mount: (options?: MountOptions) => void;
  unmount: () => void;
  reset: () => void;
  stats: () => unknown;
  tiltOn: () => number;
  tiltOff: () => number;
  tiltRegistered: () => number;
}

declare global {
  interface Window {
    __mt?: MotionHarness;
    __MT?: { reset: () => void; snapshot: () => unknown };
  }
}

const rootElement = document.getElementById('motion-demo-root');
if (!rootElement) throw new Error('缺少 #motion-demo-root 容器');
const root = createRoot(rootElement);

function mount(options: MountOptions = {}): void {
  const theme = options.theme ?? '02';
  document.documentElement.dataset.theme = theme;
  flushSync(() => {
    root.render(
      <StrictMode>
        <Stage theme={theme} cards={options.cards ?? 6} depth={options.depth ?? 9} />
      </StrictMode>,
    );
  });
}

function unmount(): void {
  flushSync(() => {
    root.render(null);
  });
}

const harness: MotionHarness = {
  ready: true,
  mount,
  unmount,
  reset() {
    window.__MT?.reset();
  },
  stats() {
    return window.__MT?.snapshot() ?? null;
  },
  tiltOn() {
    return document.querySelectorAll('[data-tilt="on"]').length;
  },
  tiltOff() {
    return document.querySelectorAll('[data-tilt="off"]').length;
  },
  tiltRegistered() {
    return document.querySelectorAll('[data-tilt]').length;
  },
};

window.__mt = harness;

// 人工浏览时自动挂载；断言脚本用 ?auto=0 关掉，自己控制挂载时机
const params = new URLSearchParams(window.location.search);
if (params.get('auto') !== '0') {
  const themeParam = params.get('theme');
  const theme: Theme =
    themeParam === '01' || themeParam === '02' || themeParam === '03' ? themeParam : '02';
  const cards = Number(params.get('cards') ?? '6') || 6;
  mount({ theme, cards });
}
