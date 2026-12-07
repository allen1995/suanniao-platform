/* ============================================================================
 * Progress · 进度条（组 B）
 *
 * 宽度真的按 value 走：百分比以 CSS 变量 --p 写进 style，
 * 轨道内层用 w-[var(--p)]，所以同一个组件不同 value → 不同宽度，
 * 不存在「宽度写死、只改数字」的情况。
 * 内联 style 只承载 --p 这一个动态变量（契约允许的唯一例外）。
 *
 * tone 三档只做「强调 / 安静 / 危险」的语义区分：
 *   accent = primary（正向进度）、muted = outline（次要/未达标）、
 *   danger = error。不用红绿表达涨跌，进度条本身没有涨跌语义。
 * ========================================================================== */

import { forwardRef, useId } from 'react';
import type { CSSProperties, HTMLAttributes, ReactNode } from 'react';

import { cn } from './cn';

export interface ProgressProps extends Omit<HTMLAttributes<HTMLDivElement>, 'children'> {
  value: number;
  /** 默认 100 */
  max?: number;
  label?: ReactNode;
  /** 默认 accent */
  tone?: 'accent' | 'muted' | 'danger';
  /** 默认 md */
  size?: 'sm' | 'md';
}

const TRACK: Record<NonNullable<ProgressProps['size']>, string> = {
  sm: 'h-1',
  md: 'h-2',
};

const TONE: Record<NonNullable<ProgressProps['tone']>, string> = {
  accent: 'bg-primary',
  muted: 'bg-outline',
  danger: 'bg-error',
};

/** 保留 2 位小数，避免 1/3 这类值把 style 写成无限小数 */
function toPercent(value: number, max: number): number {
  if (!Number.isFinite(value) || !Number.isFinite(max) || max <= 0) return 0;
  const pct = (value / max) * 100;
  return Math.round(Math.min(100, Math.max(0, pct)) * 100) / 100;
}

export const Progress = forwardRef<HTMLDivElement, ProgressProps>(function Progress(props, ref) {
  const {
    value,
    max = 100,
    label,
    tone = 'accent',
    size = 'md',
    className,
    ...rest
  } = props;

  const labelId = useId();
  const pct = toPercent(value, max);
  const clampedValue = Number.isFinite(value)
    ? Math.min(max, Math.max(0, value))
    : 0;

  return (
    <div ref={ref} className={cn('w-full', className)} {...rest}>
      {label !== undefined ? (
        <div className="mb-1.5 flex items-baseline justify-between gap-2">
          <span id={labelId} className="truncate text-xs text-on-surface-variant">
            {label}
          </span>
          <span className="font-mono text-xs tabular-nums text-on-surface-variant">
            {pct}%
          </span>
        </div>
      ) : null}

      <div
        role="progressbar"
        aria-valuenow={clampedValue}
        aria-valuemin={0}
        aria-valuemax={max}
        aria-labelledby={label !== undefined ? labelId : undefined}
        className={cn(
          'w-full overflow-hidden rounded-full bg-surface-container-highest',
          TRACK[size],
        )}
      >
        <div
          style={{ '--p': `${pct}%` } as CSSProperties}
          className={cn(
            'h-full w-[var(--p)] rounded-full',
            'transition-[width] duration-[var(--sn-t-base)] ease-[var(--sn-ease)]',
            'motion-reduce:transition-none',
            TONE[tone],
          )}
        />
      </div>
    </div>
  );
});

Progress.displayName = 'Progress';
