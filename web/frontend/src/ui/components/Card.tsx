/* ============================================================================
 * Card · 通用容器（组 B）
 *
 * 结构：可选头部（title / subtitle / actions）+ 内容区。
 * 三个正交维度：
 *   padding    —— none / sm / md / lg（16px = md = p-4）
 *   depth      —— 阴影层级 flat / raised / float，只影响阴影，不影响布局
 *   interactive—— hover 提亮 + 手型指针（纯视觉提示，不接管点击）
 *   tilt       —— 3D 倾斜，由 useTilt 驱动
 *
 * tilt 的两条硬要求：
 *   1) reduced-motion 下「根本不挂」：TiltMounter 子组件只在 tilt && !reduced
 *      时渲染，因此 useTilt 连调用都不发生——不解监听、不排 rAF、
 *      也不往元素上写 data-tilt（不是写成 off，是根本没有）。
 *   2) tilt 与 interactive 正交：两者同时为 true 时，transform 由 tilt 独占，
 *      background-color 的过渡由 interactive 独占，互不覆盖。
 *
 * 颜色一律走语义令牌，零裸色值。
 * ========================================================================== */

import { forwardRef, useCallback, useRef } from 'react';
import type { ForwardedRef, HTMLAttributes, ReactNode, RefObject } from 'react';

import { useReducedMotion } from '../motion';
import { useTilt } from '../useTilt';
import { cn } from './cn';

export interface CardProps extends Omit<HTMLAttributes<HTMLDivElement>, 'title'> {
  title?: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  /** 内边距档位，默认 md（p-4 = 16px） */
  padding?: 'none' | 'sm' | 'md' | 'lg';
  /** hover 提亮 + cursor-pointer */
  interactive?: boolean;
  /** 3D 倾斜；reduced-motion 下静默不挂 */
  tilt?: boolean;
  /** 阴影层级 */
  depth?: 'flat' | 'raised' | 'float';
}

const PADDING: Record<NonNullable<CardProps['padding']>, string> = {
  none: 'p-0',
  sm: 'p-3',
  md: 'p-4',
  lg: 'p-6',
};

const DEPTH: Record<NonNullable<CardProps['depth']>, string> = {
  flat: 'shadow-none',
  raised: 'shadow-md',
  float: 'shadow-xl',
};

/** useTilt 的固定档位：数值属于「手感」，由这里统一，不对外暴露，
 *  免得和 depth（阴影层级）混淆。 */
const TILT_DEPTH_PX = 6;

interface TiltMounterProps {
  target: RefObject<HTMLDivElement | null>;
}

/** 只负责把 useTilt 挂到目标元素上，本身不产生任何 DOM。
 *  父组件在不该倾斜时**不渲染**它 → reduced-motion 下彻底不挂。 */
function TiltMounter({ target }: TiltMounterProps): null {
  useTilt(target, { depth: TILT_DEPTH_PX });
  return null;
}

/** 把内部 ref（给 useTilt 用）与外部 forwardedRef 合到同一个节点上。 */
function assignRef(
  node: HTMLDivElement | null,
  inner: RefObject<HTMLDivElement | null>,
  outer: ForwardedRef<HTMLDivElement>,
): void {
  inner.current = node;
  if (typeof outer === 'function') outer(node);
  else if (outer) outer.current = node;
}

export const Card = forwardRef<HTMLDivElement, CardProps>(function Card(props, ref) {
  const {
    title,
    subtitle,
    actions,
    padding = 'md',
    interactive = false,
    tilt = false,
    depth = 'raised',
    className,
    children,
    ...rest
  } = props;

  // 先判 reduced-motion：true 时下面连 TiltMounter 都不渲染
  const reduced = useReducedMotion();
  const tiltOn = tilt && !reduced;

  const innerRef = useRef<HTMLDivElement | null>(null);
  const setRef = useCallback(
    (node: HTMLDivElement | null) => {
      assignRef(node, innerRef, ref);
    },
    [ref],
  );

  const hasHeader = title !== undefined || subtitle !== undefined || actions !== undefined;

  return (
    <div
      ref={setRef}
      className={cn(
        'relative rounded-xl border border-outline-variant bg-surface-container text-on-surface',
        PADDING[padding],
        DEPTH[depth],
        interactive &&
          'cursor-pointer transition-colors duration-[var(--sn-t-fast)] ease-[var(--sn-ease)] ' +
            'hover:bg-surface-container-high focus-visible:outline-none ' +
            'focus-visible:ring-2 focus-visible:ring-primary/60',
        className,
      )}
      {...rest}
    >
      {tiltOn ? <TiltMounter target={innerRef} /> : null}

      {hasHeader ? (
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            {title !== undefined ? (
              <div className="truncate text-sm font-semibold text-on-surface">{title}</div>
            ) : null}
            {subtitle !== undefined ? (
              <div className="mt-0.5 truncate text-xs text-on-surface-variant">{subtitle}</div>
            ) : null}
          </div>
          {actions !== undefined ? (
            <div className="flex shrink-0 items-center gap-2">{actions}</div>
          ) : null}
        </div>
      ) : null}

      {children !== undefined ? (
        <div className={cn(hasHeader && 'mt-3')}>{children}</div>
      ) : null}
    </div>
  );
});

Card.displayName = 'Card';
