import { forwardRef } from 'react';
import type { CSSProperties, HTMLAttributes } from 'react';

import { useReducedMotion } from '../motion';
import { cn } from './cn';

export interface SkeletonProps extends HTMLAttributes<HTMLDivElement> {
  variant?: 'text' | 'block' | 'circle';
  /** 仅 variant="text" 生效，1-5 行，超出夹到边界。 */
  lines?: number;
  width?: string;
  height?: string;
}

/** 动态尺寸走 CSS 变量（规则 7 允许的唯一内联场景），类名里只读 var()。 */
type VarStyle = CSSProperties & Record<`--${string}`, string | number | undefined>;

const MIN_LINES = 1;
const MAX_LINES = 5;

const VARIANT_CLASS = {
  text: 'h-[var(--sk-h,0.875rem)] rounded',
  block: 'h-[var(--sk-h,4rem)] rounded-lg',
  circle: 'aspect-square rounded-full',
} as const;

/** 多行时末行短一截，读起来更像段落。用类名而不是内联宽度。 */
const LINE_WIDTH_CLASS = ['w-full', 'w-full', 'w-[94%]', 'w-[88%]', 'w-[62%]'] as const;

function clampLines(value: number): number {
  if (!Number.isFinite(value)) return MIN_LINES;
  return Math.min(MAX_LINES, Math.max(MIN_LINES, Math.trunc(value)));
}

/**
 * 骨架屏。shimmer 用 animate-pulse；`prefers-reduced-motion` 下既走
 * `motion-reduce:animate-none`（纯 CSS 兜底），也由 useReducedMotion() 直接不加动画类，
 * 两条路径都能保证 getComputedStyle().animationName === 'none'。
 */
export const Skeleton = forwardRef<HTMLDivElement, SkeletonProps>(function Skeleton(props, ref) {
  const {
    variant = 'text',
    lines = 1,
    width,
    height,
    className,
    style,
    ...rest
  } = props;

  const reduced = useReducedMotion();
  const count = variant === 'text' ? clampLines(lines) : 1;

  const vars: VarStyle = { ...style };
  if (width) vars['--sk-w'] = width;
  if (height) vars['--sk-h'] = height;

  const bar = cn(
    // 底色取 on-surface 的 10%：浅底主题靠深色浮起、深底主题靠浅色浮起，两端都能看见
    'block bg-on-surface/10',
    reduced ? 'motion-reduce:animate-none' : 'animate-pulse motion-reduce:animate-none',
    VARIANT_CLASS[variant],
  );

  if (variant !== 'text' || count === 1) {
    return (
      <div
        ref={ref}
        aria-hidden="true"
        style={vars}
        className={cn('w-[var(--sk-w,100%)]', bar, className)}
        {...rest}
      />
    );
  }

  return (
    <div
      ref={ref}
      aria-hidden="true"
      style={vars}
      className={cn('flex w-[var(--sk-w,100%)] flex-col gap-2', className)}
      {...rest}
    >
      {Array.from({ length: count }, (_, index) => (
        <span
          key={index}
          className={cn(bar, LINE_WIDTH_CLASS[index === count - 1 ? LINE_WIDTH_CLASS.length - 1 : index])}
        />
      ))}
    </div>
  );
});

Skeleton.displayName = 'Skeleton';
