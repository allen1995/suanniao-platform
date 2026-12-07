/* ============================================================================
 * 蒜鸟 · 卡片 3D 倾斜（fx.js 没有这一层，是 React 版新增的微交互）
 *
 * 性能保护（硬要求）：同屏倾斜卡片数 > 24 时，所有卡片的 tilt 一律自动关闭，
 * 直到数量回落到阈值以内。判定是全局的——不是「第 25 张不倾斜」，而是
 * 「一旦超过 24 张，全部停」（避免前 24 张还在逐帧跑 transform 造成掉帧）。
 *
 * reduced-motion 生效时：不注册、不挂监听、不排 rAF（连 data-tilt="on" 都不给）。
 * ========================================================================== */

import { useEffect } from 'react';
import type { RefObject } from 'react';
import { useReducedMotion } from './motion';

/** 默认阈值：>24 张即全关 */
export const TILT_CARD_LIMIT = 24;

export interface TiltOptions {
  /** 倾斜深度：卡片边缘处最大位移像素数，默认 8 */
  depth?: number;
  /** 最大旋转角（度），默认 9 */
  maxAngle?: number;
  /** 透视距离（px），默认 900 */
  perspective?: number;
  /** 同屏卡片数上限，默认 24，> 该值时全部关闭 */
  limit?: number;
  /** 强制关闭 */
  disabled?: boolean;
}

/** 已注册（同屏存活）的卡片集合 */
const registry = new Set<Element>();
/** 阈值变化时需要重新判定的监听器 */
const watchers = new Set<() => void>();

function notifyAll(): void {
  for (const fn of Array.from(watchers)) fn();
}

/** 当前注册的卡片数（供调试与断言使用） */
export function tiltCardCount(): number {
  return registry.size;
}

export function useTilt(ref: RefObject<HTMLElement | null>, options: TiltOptions = {}): void {
  const reduced = useReducedMotion();
  const {
    depth = 8,
    maxAngle = 9,
    perspective = 900,
    limit = TILT_CARD_LIMIT,
    disabled = false,
  } = options;

  useEffect(() => {
    const el = ref.current;
    if (!el) return;

    if (disabled || reduced) {
      el.dataset.tilt = 'off';
      return () => {
        delete el.dataset.tilt;
      };
    }

    let attached = false;
    let raf = 0;
    let rx = 0;
    let ry = 0;
    let tx = 0;
    let ty = 0;

    const apply = (): void => {
      raf = 0;
      if (!attached) return;
      el.style.transform =
        `perspective(${perspective}px) translate3d(${tx.toFixed(2)}px, ${ty.toFixed(2)}px, 0) ` +
        `rotateX(${rx.toFixed(2)}deg) rotateY(${ry.toFixed(2)}deg)`;
    };

    const reset = (): void => {
      if (raf) {
        window.cancelAnimationFrame(raf);
        raf = 0;
      }
      el.style.removeProperty('transform');
      rx = 0;
      ry = 0;
      tx = 0;
      ty = 0;
    };

    const onMove = (event: PointerEvent): void => {
      const rect = el.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      // -0.5 .. 0.5
      const px = (event.clientX - rect.left) / rect.width - 0.5;
      const py = (event.clientY - rect.top) / rect.height - 0.5;
      ry = px * maxAngle * 2;
      rx = -py * maxAngle * 2;
      tx = px * depth * 2;
      ty = py * depth * 2;
      if (!raf) raf = window.requestAnimationFrame(apply);
    };

    const detach = (): void => {
      el.removeEventListener('pointermove', onMove);
      el.removeEventListener('pointerleave', reset);
      attached = false;
      reset();
    };

    const evaluate = (): void => {
      const enabled = registry.size <= limit;
      // 无论开还是关都要落一个终态标记，便于断言「>24 张时全部为 off」
      el.dataset.tilt = enabled ? 'on' : 'off';
      if (enabled === attached) return;
      if (enabled) {
        el.addEventListener('pointermove', onMove, { passive: true });
        el.addEventListener('pointerleave', reset);
        attached = true;
      } else {
        detach();
      }
    };

    registry.add(el);
    watchers.add(evaluate);
    notifyAll();

    return () => {
      watchers.delete(evaluate);
      registry.delete(el);
      detach();
      delete el.dataset.tilt;
      notifyAll();
    };
  }, [reduced, ref, depth, maxAngle, perspective, limit, disabled]);
}
