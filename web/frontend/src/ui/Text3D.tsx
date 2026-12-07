/* ============================================================================
 * Text3D · 3D 文字特效（视觉特效工具，不是原子组件）
 *
 * 位置说明：故意放在 ui/ 根目录、与 motion.ts / useTilt.ts 并列，不进
 * ui/components/。M2-3-contract.md 把原子组件锁死为 12 个，3D 字是「特效」
 * 不是控件，放这里契约字面仍成立；首页 hero / 空态插画区 / 成片墙标题 /
 * 404 复用时直接 import，不必过 components/index.ts。
 *
 * 只有两种形态，明确不做 WebGL（中文字形转几何几十 MB，构建成本不可接受，
 * 见重构方案 §1.7 的技术判断）：
 *
 *   A. extrude（挤出式）—— 多层 text-shadow 堆出厚度，最多 8 层。
 *      适合 40–64px 标题、按钮文字。零额外 DOM，一个 text node 就够。
 *
 *   B. layered（Z 轴分层）—— 每字一个 span，各自 translateZ(0–24px)，
 *      父级 perspective；指针视差旋转 **硬上限 ±4°**。适合 hero 主标题、
 *      404、空态。
 *
 * 使用范围（方案规定，代码层面不强制，交给调用方）：只用首页 hero / 空态
 * 插画区 / 成片墙标题 / 404 四处；**数据区绝不用**——数字被挤出或分层后
 * 字形会走样，让人把 8 读成 0。
 *
 * 三条硬约束：
 *   1. 零裸色值：厚度/投影只用 --sn-* 令牌或 color-mix() 做令牌调和。
 *   2. reduced-motion 下视差彻底关掉：不注册 pointermove、不排 rAF、
 *      不写内联 transform 变量——只在元素上落一个 data-t3d="static"。
 *   3. 视差角度 ≤ 4°（LAYERED_MAX_ANGLE），越界一律 clamp，不与「手感」妥协。
 * ========================================================================== */

import { createElement, useEffect, useMemo, useRef } from 'react';
import type { CSSProperties, ElementType, HTMLAttributes } from 'react';

import { useReducedMotion } from './motion';
import './text3d.css';

export type Text3DVariant = 'extrude' | 'layered';

/** 允许的宿主标签：标题语义用 h1/h2/h3，行内场合用 span。 */
export type Text3DTag = 'span' | 'div' | 'p' | 'h1' | 'h2' | 'h3';

/** 视差旋转角硬上限（度）。改大之前先读方案 §1.7 的「±4° 以内」。 */
const LAYERED_MAX_ANGLE = 4;

/** layered 最远层的 translateZ 上限（px）。24px 是方案给的区间端点。 */
const LAYERED_Z_MAX = 24;

export interface Text3DProps extends Omit<HTMLAttributes<HTMLElement>, 'children'> {
  /** 文字内容。layered 会按字拆 span，空格原样保留。 */
  text: string;
  /** 形态，默认 extrude */
  variant?: Text3DVariant;
  /** 宿主标签，默认 span */
  as?: Text3DTag;
  /** layered 最远一层的 translateZ（px），默认 24，超 24 会被夹回 24 */
  zRange?: number;
}

/** 空格也算一层，但 z 固定 0：留白不该被推远，否则字与字之间会「飘」 */
interface LayerChar {
  ch: string;
  z: number;
  space: boolean;
}

/**
 * 把文本拆成逐字图层，z 在 0..zRange 之间均匀分布。
 * 单字时落在区间中点，避免只有一个字却顶到最前层的怪相。
 */
function splitLayers(text: string, zRange: number): LayerChar[] {
  const chars = Array.from(text);
  const visible = chars.filter((ch) => !/\s/.test(ch)).length;
  const span = Math.max(1, visible - 1);
  const maxZ = Math.min(LAYERED_Z_MAX, Math.max(0, zRange));

  let seen = 0;
  return chars.map((ch) => {
    if (/\s/.test(ch)) return { ch, z: 0, space: true };
    const ratio = visible <= 1 ? 0.5 : seen / span;
    seen += 1;
    return { ch, z: Math.round(ratio * maxZ), space: false };
  });
}

/** 角度夹取：视差是装饰，4° 之外一律不收。 */
function clampAngle(deg: number): number {
  return Math.max(-LAYERED_MAX_ANGLE, Math.min(LAYERED_MAX_ANGLE, deg));
}

export function Text3D({
  text,
  variant = 'extrude',
  as = 'span',
  zRange = LAYERED_Z_MAX,
  className,
  ...rest
}: Text3DProps) {
  const hostRef = useRef<HTMLElement | null>(null);
  const reduced = useReducedMotion();
  const chars = useMemo(() => splitLayers(text, zRange), [text, zRange]);

  /* 视差：只有 layered 且非 reduced-motion 才挂监听。
   * 角度写在 CSS 变量上（--t3d-rx / --t3d-ry），由 CSS 与每字的 translateZ
   * 组合成 transform——JS 每帧只写 2 个变量，不碰 5 个 span 的 style。 */
  useEffect(() => {
    if (variant !== 'layered') return;

    const el = hostRef.current;
    if (!el) return;

    if (reduced) {
      // 彻底关掉：不注册、不排 rAF、连变量都不写（保留 CSS 里的 0deg 兜底）
      el.dataset.t3d = 'static';
      return () => {
        delete el.dataset.t3d;
      };
    }

    el.dataset.t3d = 'parallax';

    let raf = 0;
    let rx = 0;
    let ry = 0;

    const apply = (): void => {
      raf = 0;
      el.style.setProperty('--t3d-rx', `${rx.toFixed(2)}deg`);
      el.style.setProperty('--t3d-ry', `${ry.toFixed(2)}deg`);
    };

    const reset = (): void => {
      if (raf) {
        window.cancelAnimationFrame(raf);
        raf = 0;
      }
      rx = 0;
      ry = 0;
      el.style.removeProperty('--t3d-rx');
      el.style.removeProperty('--t3d-ry');
    };

    const onMove = (event: PointerEvent): void => {
      const rect = el.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      // -0.5 .. 0.5 → 乘 2 归一到 -1..1，再乘最大角；两端正好 ±4°
      const nx = (event.clientX - rect.left) / rect.width - 0.5;
      const ny = (event.clientY - rect.top) / rect.height - 0.5;
      ry = clampAngle(nx * 2 * LAYERED_MAX_ANGLE);
      rx = clampAngle(-ny * 2 * LAYERED_MAX_ANGLE);
      if (!raf) raf = window.requestAnimationFrame(apply);
    };

    el.addEventListener('pointermove', onMove, { passive: true });
    el.addEventListener('pointerleave', reset);

    return () => {
      el.removeEventListener('pointermove', onMove);
      el.removeEventListener('pointerleave', reset);
      reset();
      delete el.dataset.t3d;
    };
  }, [reduced, variant]);

  const host = [variant === 'extrude' ? 't3d t3d-extrude' : 't3d t3d-layered', className]
    .filter(Boolean)
    .join(' ');

  /* extrude：单个 text node，厚度全部由 text3d.css 的 text-shadow 叠出来。
   * 不拆字——拆了反而会让字间距被 inline-block 吃掉，中文标题会挤在一起。 */
  const children =
    variant === 'extrude'
      ? text
      : chars.map((c, i) =>
          c.space ? (
            <span key={`s${i}`} className="t3d-space">
              {c.ch}
            </span>
          ) : (
            <span
              key={`c${i}`}
              className="t3d-char"
              // 每字的 z 只能走 CSS 变量：transform 由 CSS 组装，JS 不逐帧改 5 个节点
              style={{ ['--t3d-z' as string]: c.z } as CSSProperties}
            >
              {c.ch}
            </span>
          ),
        );

  /* 宿主标签可换（h1/h2/span），ref 统一按 HTMLElement 收；
   * createElement 避免 JSX 动态标签在 union 类型上的 ref 推断噪音。 */
  const Comp = as as ElementType;

  return createElement(
    Comp,
    {
      ...rest,
      ref: hostRef,
      className: host,
      // layered 的逐字 span 是视觉副本，读屏只念一次整句
      ...(variant === 'layered' ? { 'aria-label': text } : {}),
    },
    variant === 'layered' ? (
      <span className="t3d-layer" aria-hidden="true">
        {children}
      </span>
    ) : (
      children
    ),
  );
}
