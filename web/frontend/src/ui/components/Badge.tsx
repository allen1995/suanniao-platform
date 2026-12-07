/* ============================================================================
 * Badge · 状态徽标（组 B）
 *
 * 状态靠「文字 + 色点」两条通道表达，色点只是辅助：
 *   children 为空时组件直接不渲染（返回 null），从结构上杜绝「只有一个色块」。
 *   dev 环境额外打一条 warning，提醒调用方补文字。
 *
 * tone 只映射到四个语义槽位（accent→primary、neutral→outline、
 * muted→outline-variant、danger→error），不引入第五种颜色。
 * ========================================================================== */

import { forwardRef } from 'react';
import type { HTMLAttributes, ReactNode } from 'react';

import { cn } from './cn';

export interface BadgeProps extends HTMLAttributes<HTMLSpanElement> {
  /** 默认 neutral */
  tone?: 'accent' | 'neutral' | 'muted' | 'danger';
  /** 默认 true；色点随 tone 走 */
  dot?: boolean;
  /** 默认 md */
  size?: 'sm' | 'md';
  children?: ReactNode;
}

const TONE: Record<NonNullable<BadgeProps['tone']>, string> = {
  accent: 'border-primary/30 bg-primary/10 text-primary',
  neutral: 'border-outline-variant bg-surface-container-high text-on-surface-variant',
  muted: 'border-outline-variant/60 bg-surface-container text-on-surface-variant/80',
  danger: 'border-error/30 bg-error/10 text-error',
};

const DOT: Record<NonNullable<BadgeProps['tone']>, string> = {
  accent: 'bg-primary',
  neutral: 'bg-outline',
  muted: 'bg-outline-variant',
  danger: 'bg-error',
};

const SIZE: Record<NonNullable<BadgeProps['size']>, string> = {
  sm: 'h-5 gap-1 px-1.5 text-[11px]',
  md: 'h-6 gap-1.5 px-2 text-xs',
};

export const Badge = forwardRef<HTMLSpanElement, BadgeProps>(function Badge(props, ref) {
  const { tone = 'neutral', dot = true, size = 'md', className, children, ...rest } = props;

  const hasText =
    children !== undefined &&
    children !== null &&
    !(typeof children === 'string' && children.trim() === '');

  if (!hasText) {
    if (import.meta.env.DEV) {
      console.warn('[Badge] children 不能为空：状态必须由「文字 + 色点」共同表达。');
    }
    return null;
  }

  return (
    <span
      ref={ref}
      className={cn(
        'inline-flex items-center rounded-full border font-medium leading-none whitespace-nowrap',
        SIZE[size],
        TONE[tone],
        className,
      )}
      {...rest}
    >
      {dot ? (
        <span
          aria-hidden="true"
          className={cn('h-1.5 w-1.5 shrink-0 rounded-full', DOT[tone])}
        />
      ) : null}
      {children}
    </span>
  );
});

Badge.displayName = 'Badge';
